"""Read-only endpoints for the shared job database: public job postings and board status. No personal data
is returned. The one per-user option, fits_profile, filters with the logged-in user's own settings."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .auth import optional_user
from .filters import check, recent, search_settings
from .models import Board, Job, Profile, User
from .schemas import BoardOut, JobDetail, JobPage, JobSummary, ProfileIn, Stats

router = APIRouter(prefix="/api", tags=["jobs"])


def _summary(job: Job) -> JobSummary:
    return JobSummary.model_validate({**job.__dict__, "source": job.board.source})


@router.get("/jobs", response_model=JobPage, summary="Search the shared job list")
def list_jobs(
    q: str | None = Query(None, description="Words that must all appear in the title or company, e.g. 'data analyst'"),
    location: str | None = Query(None, description="Text the location must contain, e.g. 'remote' or 'san francisco'"),
    source: str | None = Query(None, description="greenhouse, lever, ashby or workday"),
    company: str | None = Query(None, description="Text the company name must contain"),
    max_age_days: int | None = Query(None, ge=1, le=365, description="Default: the site's cutoff (21 days)"),
    include_closed: bool = Query(False, description="Also show postings that have closed"),
    fits_profile: bool = Query(False, description="Only jobs that pass my profile's filters (login required)"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: User | None = Depends(optional_user),
    db: Session = Depends(get_db),
):
    conditions = [recent(max_age_days or get_settings().job_max_age_days)]
    if not include_closed:
        conditions.append(Job.closed_at.is_(None))
    for word in (q or "").split():
        pattern = f"%{word}%"
        conditions.append(or_(Job.title.ilike(pattern), Job.company.ilike(pattern)))
    if location:
        conditions.append(Job.location.ilike(f"%{location}%"))
    if company:
        conditions.append(Job.company.ilike(f"%{company}%"))
    if source:
        conditions.append(Board.source == source)

    base = select(Job).join(Board).where(*conditions)
    newest_first = (Job.posted_at.desc().nulls_last(), Job.first_seen.desc(), Job.id)
    if fits_profile:
        # The profile filters are Python functions shared with the CLI, so they run here rather than in
        # SQL: fine for a few thousand postings. Stage 5 stores each user's results instead.
        if user is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please log in.")
        profile = db.get(Profile, user.id)
        search = search_settings(profile or ProfileIn())
        fitting = [job for job in db.scalars(base.order_by(*newest_first)) if check(job, search) == "match"]
        return JobPage(total=len(fitting), limit=limit, offset=offset,
                       items=[_summary(j) for j in fitting[offset:offset + limit]])
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    rows = db.scalars(base.order_by(*newest_first).limit(limit).offset(offset)).all()
    return JobPage(total=total, limit=limit, offset=offset, items=[_summary(j) for j in rows])


@router.get("/jobs/{job_id:path}", response_model=JobDetail, summary="One job, with its full description")
def get_job(job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return JobDetail.model_validate({**job.__dict__, "source": job.board.source})


@router.get("/boards", response_model=list[BoardOut], summary="Every job board and how its last fetch went")
def list_boards(db: Session = Depends(get_db)):
    open_counts = dict(db.execute(select(Job.board_id, func.count()).where(Job.closed_at.is_(None))
                                  .group_by(Job.board_id)).all())
    boards = db.scalars(select(Board).order_by(Board.source, Board.slug)).all()
    return [BoardOut.model_validate({**b.__dict__, "open_jobs": open_counts.get(b.id, 0)}) for b in boards]


@router.get("/stats", response_model=Stats, summary="Totals for the shared job database")
def stats(db: Session = Depends(get_db)):
    days = get_settings().job_max_age_days
    count = lambda *where: db.scalar(select(func.count()).select_from(Job).where(*where))
    return Stats(
        boards=db.scalar(select(func.count()).select_from(Board)),
        boards_failing=db.scalar(select(func.count()).select_from(Board).where(Board.last_error.is_not(None))),
        jobs_total=count(),
        jobs_open=count(Job.closed_at.is_(None)),
        jobs_closed=count(Job.closed_at.is_not(None)),
        jobs_recent_open=count(Job.closed_at.is_(None), recent(days)),
        job_max_age_days=days,
        last_fetch=db.scalar(select(func.max(Board.last_fetched_at))),
    )
