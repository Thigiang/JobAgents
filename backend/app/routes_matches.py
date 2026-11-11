"""A user's saved jobs (rows in job_matches). Every endpoint here requires a login, and every query is
limited to the logged-in user's own rows.

Someone else's match is answered with 404 "not found", exactly like a match that doesn't exist, so the
API never confirms that another user's item exists.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import current_user
from .db import get_db
from .models import Job, JobMatch, User
from .routes_jobs import _summary
from .schemas import MatchCreate, MatchOut, MatchUpdate, UserStatus

router = APIRouter(prefix="/api/matches", tags=["my saved jobs"])


def _out(match: JobMatch, job: Job) -> MatchOut:
    return MatchOut(id=match.id, status=match.status, score=match.score, created_at=match.created_at,
                    applied_at=match.applied_at, job=_summary(job))


def _own_match(db: Session, user: User, match_id: int) -> JobMatch:
    match = db.scalar(select(JobMatch).where(JobMatch.id == match_id, JobMatch.user_id == user.id))
    if match is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Saved job not found")
    return match


@router.get("", response_model=list[MatchOut], summary="My saved jobs")
def list_matches(status_: UserStatus | None = Query(None, alias="status"), user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    query = select(JobMatch, Job).join(Job).where(JobMatch.user_id == user.id)
    if status_:
        query = query.where(JobMatch.status == status_)
    return [_out(m, j) for m, j in db.execute(query.order_by(JobMatch.created_at.desc(), JobMatch.id.desc()))]


@router.post("", response_model=MatchOut, status_code=201, summary="Save a job to my list")
def save_job(body: MatchCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    job = db.get(Job, body.job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    if db.scalar(select(JobMatch).where(JobMatch.user_id == user.id, JobMatch.job_id == job.id)):
        raise HTTPException(status.HTTP_409_CONFLICT, "This job is already in your list")
    match = JobMatch(user_id=user.id, job_id=job.id)
    db.add(match)
    db.commit()
    return _out(match, job)


@router.patch("/{match_id}", response_model=MatchOut, summary="Change a saved job's status")
def update_match(match_id: int, body: MatchUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    match = _own_match(db, user, match_id)
    match.status = body.status
    match.applied_at = datetime.now(timezone.utc) if body.status == "applied" else None
    db.commit()
    return _out(match, db.get(Job, match.job_id))


@router.delete("/{match_id}", status_code=204, summary="Remove a job from my list")
def remove_match(match_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(_own_match(db, user, match_id))
    db.commit()
