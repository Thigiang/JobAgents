"""A user's matches (rows in job_matches): jobs their filters picked, plus jobs they saved by hand, with the
AI's score for each. Every endpoint here requires a login, and every query is limited to the user's own rows.

Someone else's match is answered with 404 "not found", exactly like a match that doesn't exist, so the
API never confirms that another user's item exists.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import current_user
from .config import get_settings
from .db import get_db
from .models import Job, JobMatch, Profile, TailoredResume, User
from .routes_jobs import _summary
from .schemas import MatchCreate, MatchDetail, MatchOut, MatchUpdate, UserStatus
from .scoring import active_resume, fingerprint, model_name, spending_block
from .tailoring import delete_files

router = APIRouter(prefix="/api/matches", tags=["my matches"])


def _current_stamp(db: Session, user: User) -> str | None:
    """The fingerprint a fresh score would get now (None without a resume)."""
    resume = active_resume(db, user.id)
    return fingerprint(resume.text, db.get(Profile, user.id), model_name()) if resume else None


def _fields(match: JobMatch, job: Job, stamp: str | None) -> dict:
    s = get_settings()
    verdict = match.analysis or match.verdict or {}
    if match.score is not None:
        scoring = "scored"
    elif s.scorer_mode == "off":
        scoring = "off"
    elif match.score_attempts >= s.max_score_attempts:
        scoring = "failed"
    else:
        scoring = "waiting"
    return dict(
        id=match.id, status=match.status, origin=match.origin, score=match.score,
        recommendation=verdict.get("recommendation"), summary=verdict.get("summary"),
        scoring=scoring, score_error=match.score_error,
        stale=bool(match.scored_with and stamp and match.scored_with != stamp),
        test_only=bool(verdict.get("test_only")),
        has_analysis=match.analysis is not None,
        analysis_pending=bool(match.analysis_requested_at and (match.analyzed_at is None
                                                               or match.analyzed_at < match.analysis_requested_at)),
        created_at=match.created_at, scored_at=match.scored_at, applied_at=match.applied_at, job=_summary(job),
    )


def _own_match(db: Session, user: User, match_id: int) -> JobMatch:
    match = db.scalar(select(JobMatch).where(JobMatch.id == match_id, JobMatch.user_id == user.id))
    if match is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Match not found")
    return match


def _detail(db: Session, user: User, match: JobMatch) -> MatchDetail:
    return MatchDetail(**_fields(match, db.get(Job, match.job_id), _current_stamp(db, user)),
                       verdict=match.verdict, analysis=match.analysis)


@router.get("", response_model=list[MatchOut], summary="My matches, best score first")
def list_matches(status_: UserStatus | None = Query(None, alias="status"), user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    query = select(JobMatch, Job).join(Job).where(JobMatch.user_id == user.id)
    # "filtered" = picked earlier by the filters, but the settings have changed since: hidden.
    query = query.where(JobMatch.status == status_) if status_ else query.where(JobMatch.status != "filtered")
    stamp = _current_stamp(db, user)
    rows = db.execute(query.order_by(JobMatch.score.desc().nulls_last(), JobMatch.created_at.desc(), JobMatch.id.desc()))
    return [MatchOut(**_fields(m, j, stamp)) for m, j in rows]


@router.get("/{match_id}", response_model=MatchDetail, summary="One match, with the AI's full assessment")
def get_match(match_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _detail(db, user, _own_match(db, user, match_id))


@router.post("", response_model=MatchDetail, status_code=201, summary="Save a job to my list")
def save_job(body: MatchCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    job = db.get(Job, body.job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    if db.scalar(select(JobMatch).where(JobMatch.user_id == user.id, JobMatch.job_id == job.id)):
        raise HTTPException(status.HTTP_409_CONFLICT, "This job is already in your list")
    match = JobMatch(user_id=user.id, job_id=job.id, origin="saved", status="approved")
    db.add(match)
    db.commit()
    return _detail(db, user, match)


@router.patch("/{match_id}", response_model=MatchDetail, summary="Change a match's status")
def update_match(match_id: int, body: MatchUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    match = _own_match(db, user, match_id)
    match.status = body.status
    match.applied_at = datetime.now(timezone.utc) if body.status == "applied" else None
    db.commit()
    return _detail(db, user, match)


@router.post("/{match_id}/rescore", response_model=MatchDetail,
             summary="Score again with my current resume and settings (uses AI credit)")
def rescore(match_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    match = _own_match(db, user, match_id)
    match.score = match.verdict = match.scored_at = match.score_error = None
    match.score_attempts = 0
    db.commit()
    return _detail(db, user, match)


@router.post("/{match_id}/analyze", response_model=MatchDetail,
             summary="Ask for the full analysis (uses more AI credit than a score)")
def request_analysis(match_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    match = _own_match(db, user, match_id)
    if get_settings().scorer_mode == "off":
        raise HTTPException(status.HTTP_409_CONFLICT, "AI scoring is turned off on this site right now.")
    if (block := spending_block(db, user, get_settings().analysis_estimate_usd)):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "You've used this month's AI credit." if block == "limit"
                            else "The site has reached today's AI limit. Please try again tomorrow.")
    match.analysis_requested_at = datetime.now(timezone.utc)
    match.score_attempts, match.score_error = 0, None
    db.commit()
    return _detail(db, user, match)


@router.delete("/{match_id}", status_code=204, summary="Remove a job from my list")
def remove_match(match_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    match = _own_match(db, user, match_id)
    if match.origin == "auto":
        match.status = "skipped"   # kept, or the filters would add it straight back
    else:
        for t in db.scalars(select(TailoredResume).where(TailoredResume.match_id == match.id)):
            delete_files(t)        # the rows go with the match; their files must go too
        db.delete(match)
    db.commit()
