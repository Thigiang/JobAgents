"""How my AI scoring is going: credit used this month, jobs waiting, and why scoring is paused, if it is."""
from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import billing
from .auth import current_user
from .config import get_settings
from .db import get_db
from .models import Job, JobMatch, Profile, User
from .schemas import ScoringStatus
from .scoring import active_resume, fingerprint, model_name, needs_matching, now, spending_block, user_budget

router = APIRouter(prefix="/api/scoring", tags=["my matches"])


@router.get("/status", response_model=ScoringStatus, summary="My AI credit and scoring progress")
def scoring_status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = get_settings()
    resume = active_resume(db, user.id)
    profile = db.get(Profile, user.id)
    budget = user_budget(db, user)
    mine = select(func.count()).select_from(JobMatch).join(Job).where(JobMatch.user_id == user.id,
                                                                      JobMatch.status.notin_(["filtered", "skipped"]))
    waiting = db.scalar(mine.where(JobMatch.score.is_(None), Job.closed_at.is_(None),
                                   JobMatch.score_attempts < s.max_score_attempts))
    scored = db.scalar(mine.where(JobMatch.score.is_not(None)))
    stale = 0
    if resume:
        stamp = fingerprint(resume.text, profile, model_name())
        stale = db.scalar(mine.where(JobMatch.scored_with.is_not(None), JobMatch.scored_with != stamp))
    if s.scorer_mode == "off":
        paused = "off"
    elif resume is None:
        paused = "no_resume"
    else:
        paused = spending_block(db, user, s.call_estimate_usd)
    matching = bool(s.scorer_mode != "off" and resume and profile and needs_matching(db, profile))
    today = now().date()
    resets = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
    return ScoringStatus(mode=s.scorer_mode, plan=user.plan, payments_enabled=billing.enabled(), spent_usd=round(budget.spent, 2), limit_usd=budget.limit, resets_on=resets,
                         waiting=waiting, scored=scored, stale=stale, has_resume=resume is not None,
                         has_profile=profile is not None and bool(profile.title_include), matching=matching,
                         paused=paused)
