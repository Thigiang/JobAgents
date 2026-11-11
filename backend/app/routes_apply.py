"""The apply kit: everything needed to apply to one job, in one place. Login required; only your own data.

  - /api/applicant: your contact details and standard answers (saved once, used on every kit)
  - /api/matches/{id}/kit: the kit for one job: application link, resume to send, details, drafts
  - /api/matches/{id}/drafts, /api/drafts/{id}: ask for a cover letter or an answer (AI, on request), delete one

Nothing here sends anything to an employer: you open their form and submit it yourself. Marking a job as
applied uses PATCH /api/matches/{id} (routes_matches.py).
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from jobagent.apply import application_url

from .auth import current_user
from .config import get_settings
from .db import get_db
from .models import ApplicantDetails, ApplicationDraft, Job, TailoredResume, User
from .routes_jobs import _summary
from .routes_matches import _own_match
from .routes_tailoring import _out as tailoring_out
from .schemas import (DEFAULT_QUESTIONS, ApplicantIn, ApplicantOut, ApplyKit, DraftOut, DraftRequest, ResumeOut,
                      StandardAnswer)
from .scoring import active_resume, spending_block

router = APIRouter(tags=["apply kit"])
DEFAULT_WORDS = {"cover_letter": 250, "question": 150}
FIELDS = ("first_name", "last_name", "email", "phone", "location", "linkedin", "github", "website")


def _applicant(db: Session, user: User) -> ApplicantOut:
    a = db.get(ApplicantDetails, user.id)
    if a is None:   # nothing saved yet: the login email, and the usual questions with empty answers
        return ApplicantOut(email=user.email, answers=[StandardAnswer(question=q) for q in DEFAULT_QUESTIONS])
    return ApplicantOut(**{f: getattr(a, f) for f in FIELDS}, answers=a.answers, updated_at=a.updated_at)


@router.get("/api/applicant", response_model=ApplicantOut, summary="My application details")
def get_applicant(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _applicant(db, user)


@router.put("/api/applicant", response_model=ApplicantOut, summary="Save my application details")
def save_applicant(body: ApplicantIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    a = db.get(ApplicantDetails, user.id) or ApplicantDetails(user_id=user.id)
    for f in FIELDS:
        setattr(a, f, getattr(body, f))
    a.answers = [x.model_dump() for x in body.answers]
    db.add(a)
    db.commit()
    db.refresh(a)
    return _applicant(db, user)


def _draft_out(db: Session, user: User, d: ApplicationDraft) -> DraftOut:
    out = DraftOut.model_validate(d)
    out.cost_usd = float(d.cost_usd) if d.cost_usd is not None else None
    if d.status == "queued":
        s = get_settings()
        out.waiting_for = "off" if s.scorer_mode == "off" else spending_block(db, user, s.drafting_estimate_usd)
    return out


@router.get("/api/matches/{match_id}/kit", response_model=ApplyKit, summary="Everything to apply to this job")
def apply_kit(match_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    match = _own_match(db, user, match_id)
    job = db.get(Job, match.job_id)
    tailored = db.scalar(select(TailoredResume).where(TailoredResume.match_id == match.id, TailoredResume.status == "done")
                         .order_by(TailoredResume.finished_at.desc(), TailoredResume.id.desc()).limit(1))
    resume = active_resume(db, user.id)
    drafts = db.scalars(select(ApplicationDraft).where(ApplicationDraft.match_id == match.id)
                        .order_by(ApplicationDraft.requested_at.desc(), ApplicationDraft.id.desc()))
    return ApplyKit(match_id=match.id, status=match.status, applied_at=match.applied_at, job=_summary(job),
                    apply_url=application_url({"url": job.url}) if job.url else "",
                    ai_mode=get_settings().scorer_mode,
                    resume=ResumeOut.model_validate(resume) if resume else None,
                    tailoring=tailoring_out(db, user, tailored) if tailored else None,
                    applicant=_applicant(db, user), drafts=[_draft_out(db, user, d) for d in drafts])


@router.post("/api/matches/{match_id}/drafts", response_model=DraftOut, status_code=201,
             summary="Ask for a cover letter or an answer to a form question (uses AI credit, about $0.30)")
def request_draft(match_id: int, body: DraftRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = get_settings()
    match = _own_match(db, user, match_id)
    if s.scorer_mode == "off":
        raise HTTPException(status.HTTP_409_CONFLICT, "AI is turned off on this site right now.")
    if active_resume(db, user.id) is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Upload a resume first; drafts are written from it.")
    if body.kind == "question" and len(body.question) < 5:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Paste the question from the application form.")
    count = db.scalar(select(func.count()).select_from(ApplicationDraft).where(ApplicationDraft.match_id == match.id))
    if count >= s.max_drafts_per_job:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"This job already has {count} drafts. Delete some to make new ones.")
    if (block := spending_block(db, user, s.drafting_estimate_usd)):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "You don't have enough AI credit left this month for a draft." if block == "limit"
                            else "The site has reached today's AI limit. Please try again tomorrow.")
    d = ApplicationDraft(user_id=user.id, match_id=match.id, kind=body.kind,
                         question=body.question if body.kind == "question" else "",
                         max_words=body.max_words or DEFAULT_WORDS[body.kind])
    db.add(d)
    db.commit()
    return _draft_out(db, user, d)


@router.delete("/api/drafts/{draft_id}", status_code=204, summary="Delete a draft")
def delete_draft(draft_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = db.scalar(select(ApplicationDraft).where(ApplicationDraft.id == draft_id, ApplicationDraft.user_id == user.id))
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Draft not found")
    if d.status == "running":
        raise HTTPException(status.HTTP_409_CONFLICT, "It's being written right now; try again in a minute.")
    db.delete(d)
    db.commit()
