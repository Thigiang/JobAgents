"""Tailored resumes: ask for one for a match, follow its progress, read what changed, download the files.
Login required; someone else's tailoring is answered with 404, like one that doesn't exist.

The work itself happens in the background worker (app/tailoring.py): asking only queues it.
"""
from datetime import datetime, timezone
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import current_user
from .config import get_settings
from .db import get_db
from .models import JobMatch, TailoredResume, User
from .routes_matches import _own_match
from .routes_resumes import MEDIA_TYPES
from .schemas import TailoringOut, TailorRequest
from .scoring import active_resume, spending_block
from .storage import FileStore, get_store
from .tailoring import delete_files

router = APIRouter(tags=["my tailored resumes"])
EXTENSIONS = {"latex": "tex", "docx": "docx"}


def _own(db: Session, user: User, tailoring_id: int) -> TailoredResume:
    t = db.scalar(select(TailoredResume).where(TailoredResume.id == tailoring_id, TailoredResume.user_id == user.id))
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tailored resume not found")
    return t


def _out(db: Session, user: User, t: TailoredResume) -> TailoringOut:
    waiting_for = None
    if t.status == "queued":
        s = get_settings()
        match = db.get(JobMatch, t.match_id)
        if s.scorer_mode == "off":
            waiting_for = "off"
        elif match.analysis is None or (match.analysis_requested_at and (
                match.analyzed_at is None or match.analyzed_at < match.analysis_requested_at)):
            waiting_for = "analysis"
        else:
            waiting_for = spending_block(db, user, s.tailoring_estimate_usd)
    return TailoringOut(id=t.id, match_id=t.match_id, format=t.format, status=t.status, waiting_for=waiting_for,
                        anyway=t.anyway, requested_at=t.requested_at, finished_at=t.finished_at, error=t.error,
                        pages=t.pages, file_name=t.file_name, has_file=t.file_key is not None,
                        has_pdf=t.pdf_key is not None, cost_usd=float(t.cost_usd) if t.cost_usd is not None else None,
                        test_only=t.test_only, report=t.report)


@router.post("/api/matches/{match_id}/tailor", response_model=TailoringOut, status_code=201,
             summary="Tailor my active resume to this job (uses AI credit, about $0.60)")
def request_tailoring(match_id: int, body: TailorRequest | None = None, user: User = Depends(current_user),
                      db: Session = Depends(get_db)):
    s = get_settings()
    match = _own_match(db, user, match_id)
    if s.scorer_mode == "off":
        raise HTTPException(status.HTTP_409_CONFLICT, "AI is turned off on this site right now.")
    resume = active_resume(db, user.id)
    if resume is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Upload a resume first.")
    busy = db.scalar(select(TailoredResume.id).where(TailoredResume.match_id == match.id,
                                                     TailoredResume.status.in_(["queued", "running"])))
    if busy:
        raise HTTPException(status.HTTP_409_CONFLICT, "This job's resume is already being tailored.")
    needs_analysis = match.analysis is None
    estimate = s.tailoring_estimate_usd + (s.analysis_estimate_usd if needs_analysis else 0)
    if (block := spending_block(db, user, estimate)):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "You don't have enough AI credit left this month for a tailored resume." if block == "limit"
                            else "The site has reached today's AI limit. Please try again tomorrow.")
    if needs_analysis and match.analysis_requested_at is None:
        match.analysis_requested_at = datetime.now(timezone.utc)
        match.score_attempts, match.score_error = 0, None
    t = TailoredResume(user_id=user.id, match_id=match.id, resume_id=resume.id, format=resume.format,
                       anyway=bool(body and body.anyway))
    db.add(t)
    db.commit()
    return _out(db, user, t)


@router.get("/api/matches/{match_id}/tailorings", response_model=list[TailoringOut],
            summary="Tailored resumes for this job, newest first")
def list_tailorings(match_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    match = _own_match(db, user, match_id)
    rows = db.scalars(select(TailoredResume).where(TailoredResume.match_id == match.id)
                      .order_by(TailoredResume.requested_at.desc(), TailoredResume.id.desc()))
    return [_out(db, user, t) for t in rows]


@router.get("/api/tailorings/{tailoring_id}", response_model=TailoringOut, summary="One tailored resume")
def get_tailoring(tailoring_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _out(db, user, _own(db, user, tailoring_id))


@router.get("/api/tailorings/{tailoring_id}/download", summary="Download the tailored file or its PDF")
def download(tailoring_id: int, kind: str = Query("file", pattern="^(file|pdf)$"), user: User = Depends(current_user),
             db: Session = Depends(get_db), store: FileStore = Depends(get_store)):
    t = _own(db, user, tailoring_id)
    key = t.pdf_key if kind == "pdf" else t.file_key
    if key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That file isn't available")
    ext = "pdf" if kind == "pdf" else EXTENSIONS[t.format]
    return Response(store.read(key), media_type="application/pdf" if kind == "pdf" else MEDIA_TYPES[t.format],
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(f'{t.file_name}.{ext}')}",
                             "Cache-Control": "private, no-store"})


@router.delete("/api/tailorings/{tailoring_id}", status_code=204, summary="Delete a tailored resume")
def delete_tailoring(tailoring_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    t = _own(db, user, tailoring_id)
    if t.status == "running":
        raise HTTPException(status.HTTP_409_CONFLICT, "It's being tailored right now; try again in a minute.")
    delete_files(t)
    db.delete(t)
    db.commit()
