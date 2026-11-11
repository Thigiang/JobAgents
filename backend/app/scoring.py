"""AI scoring for every user: the work the background worker (app/worker.py) does, one round at a time.

Each round:
  1. Match (free). For each active user, add the open jobs that pass their profile's filters to their list
     (job_matches, origin "auto"). Only redone when their settings changed or new jobs arrived.
  2. Full analyses the user asked for (they're waiting for these, so they go first).
  3. Tailored resumes and application answers the user asked for (app/tailoring.py, app/drafting.py).
  4. Screen (paid). Score unscored matches with Claude, one user at a time, a batch per user: the prompt
     and resume are the same for the whole batch, so the API caches them and later calls cost less.

Money is protected three ways: the scorer_mode switch ("off" unless turned on), a monthly limit per user,
and a daily limit for the whole site. Limits are checked before every call, never after.

The Claude part is the command-line tool's own Scorer (jobagent/scorer.py), given the user's resume text,
facts and preferences instead of the CLI's files.
"""
import hashlib
import logging
import random
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import anthropic
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from jobagent.costs import Usage
from jobagent.scorer import RUBRIC, FullAnalysis, Scorer, ScreenResult, finalize

from . import PROJECT_ROOT
from .config import get_settings
from .filters import check, open_jobs, search_settings
from .models import ApiCall, Job, JobMatch, Profile, Resume, User

log = logging.getLogger("jobagents.scoring")
PROMPT_PATH = PROJECT_ROOT / "prompts" / "job_matching_master_prompt.md"
FAKE_MODEL = "fake"
STOP = threading.Event()   # set by the worker on Ctrl-C: finish the current job, then stop


def now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- what a score depends on

def fingerprint(resume_text: str, profile: Profile | None, model: str) -> str:
    """Changes whenever anything the score depends on changes, so old scores can be marked out of date."""
    parts = [resume_text, profile.facts if profile else "", profile.preferences if profile else "", model]
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


def active_resume(db: Session, user_id: int) -> Resume | None:
    return db.scalar(select(Resume).where(Resume.user_id == user_id, Resume.is_active))


# ---------------------------------------------------------------- spending limits

@dataclass
class Budget:
    spent: float
    limit: float

    @property
    def left(self) -> float:
        return max(self.limit - self.spent, 0.0)


def _month_start(t: datetime) -> datetime:
    return t.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _cost_sum():
    # A call whose price is unknown counts at the estimate, so it can't slip past a limit.
    return func.coalesce(func.sum(func.coalesce(ApiCall.cost_usd, get_settings().call_estimate_usd)), 0)


def user_budget(db: Session, user: User) -> Budget:
    s = get_settings()
    spent = db.scalar(select(_cost_sum()).where(ApiCall.user_id == user.id, ApiCall.at >= _month_start(now())))
    return Budget(float(spent), s.monthly_budget_paid_usd if user.plan == "paid" else s.monthly_budget_free_usd)


def site_spent_today(db: Session) -> float:
    start = now().replace(hour=0, minute=0, second=0, microsecond=0)
    return float(db.scalar(select(_cost_sum()).where(ApiCall.at >= start)))


def spending_block(db: Session, user: User, estimate: float) -> str | None:
    """Why the next call (costing about `estimate`) may not be made, or None if it may."""
    if user_budget(db, user).left < estimate:
        return "limit"
    if site_spent_today(db) + estimate > get_settings().site_daily_budget_usd:
        return "site_limit"
    return None


def log_call(db: Session, user_id: int, job_id: str, step: str, usage: Usage):
    cost = Decimal(0) if usage.model == FAKE_MODEL else usage.cost()
    db.add(ApiCall(user_id=user_id, job_id=job_id, step=step, model=usage.model,
                   input_tokens=usage.tokens["in"], output_tokens=usage.tokens["out"],
                   cache_write_tokens=usage.tokens["cache_write"], cache_read_tokens=usage.tokens["cache_read"],
                   cost_usd=None if cost is None else Decimal(str(round(cost, 5)))))


# ---------------------------------------------------------------- who gets work done

def active_users(db: Session) -> list[User]:
    """Users who used the site recently and have a resume to score against."""
    since = now() - timedelta(days=get_settings().active_user_days)
    return list(db.scalars(select(User).where(User.last_seen_at >= since,
                                              select(Resume.id).where(Resume.user_id == User.id, Resume.is_active).exists())
                           .order_by(User.id)))


# ---------------------------------------------------------------- 1. matching (free)

def needs_matching(db: Session, profile: Profile) -> bool:
    if profile.matched_at is None or profile.updated_at > profile.matched_at:
        return True
    newest = db.scalar(select(func.max(Job.first_seen)))
    return newest is not None and newest > profile.matched_at


def match_user(db: Session, user: User, profile: Profile) -> int:
    """Add open jobs that pass the user's filters; hide auto matches that no longer do. Returns how many were added."""
    search = search_settings(profile)
    mine = {m.job_id: m for m in db.scalars(select(JobMatch).where(JobMatch.user_id == user.id))}
    added = 0
    # Without any job-title keyword, every open job would "fit" (thousands), and scoring them would use up the
    # user's credit on random jobs. So nothing is matched until they name at least one title.
    has_titles = bool(profile.title_include)
    for job in open_jobs(db) if has_titles or mine else []:
        fits = has_titles and check(job, search) == "match"
        match = mine.get(job.id)
        if fits and match is None:
            db.add(JobMatch(user_id=user.id, job_id=job.id, origin="auto", status="new"))
            added += 1
        elif fits and match.status == "filtered":
            match.status = "new"
        elif not fits and match is not None and match.origin == "auto" and match.status == "new":
            match.status = "filtered"   # kept (it may already have a paid score), just not shown
    # updated_at is set to itself, so recording the match time doesn't count as the user changing settings.
    db.execute(update(Profile).where(Profile.user_id == user.id)
               .values(matched_at=now(), updated_at=Profile.updated_at))
    return added


# ---------------------------------------------------------------- the scorers

class FakeScorer:
    """Stands in for Claude while building: believable, repeatable results, no API call, no cost."""

    def __init__(self, resume_text: str):
        self.resume_text = resume_text
        self.last_usage: Usage | None = None

    def screen(self, title, company, location, url, description):
        return self._run("SCREEN", title, company, url)

    def full(self, title, company, location, url, description):
        return self._run("FULL", title, company, url)

    def _run(self, mode, title, company, url):
        self.last_usage = None
        rng = random.Random(f"{self.resume_text}|{title}|{company}")
        breakdown = [{"category": c, "applicable": True, "points_awarded": rng.randint(max_pts // 3, max_pts),
                      "explanation": "Test score: no AI was used."} for c, max_pts in RUBRIC.items()]
        data = dict(job_title=title, company=company, score_breakdown=breakdown, mandatory_issues=[],
                    confidence="Low", top_strengths=["Test strength"], top_gaps_or_uncertainties=["Test gap"],
                    summary="A test score made without AI, for trying out the website.", limitations=["Test score"])
        if mode == "FULL":
            data.update(requirement_comparison=[], application_recommendation=dict(
                worth_the_time="Test analysis.", most_relevant_strengths="-", disqualifying_vs_learnable_gaps="-",
                what_would_change_assessment="-"),
                tailoring_handoff=dict(ranked_required_qualifications=[], ranked_preferred_qualifications=[],
                                       keywords_and_concepts=[], tailoring_priorities=[], claims_not_to_make=[]))
        result = (FullAnalysis if mode == "FULL" else ScreenResult).model_validate(data)
        self.last_usage = Usage(FAKE_MODEL)
        return {**finalize(result, mode, url), "test_only": True}


def build_scorer(resume_text: str, profile: Profile | None):
    s = get_settings()
    if s.scorer_mode == "fake":
        return FakeScorer(resume_text)
    return Scorer(PROMPT_PATH.read_text(), resume_text, profile.facts if profile else "",
                  profile.preferences if profile else "", s.scoring_model, s.scoring_effort)


def model_name() -> str:
    s = get_settings()
    return FAKE_MODEL if s.scorer_mode == "fake" else s.scoring_model


# ---------------------------------------------------------------- 2 and 3. claiming and scoring

CLAIM_TIMEOUT = timedelta(minutes=15)   # a claim older than this was left by a worker that stopped


def _unclaimed():
    return or_(JobMatch.scoring_started_at.is_(None), JobMatch.scoring_started_at < now() - CLAIM_TIMEOUT)


def _claim(db: Session, query, limit: int) -> list[int]:
    """Mark up to `limit` matches as being worked on. SKIP LOCKED lets several workers run side by side
    without ever picking the same job."""
    ids = list(db.scalars(query.with_only_columns(JobMatch.id).limit(limit)
                       .with_for_update(skip_locked=True, of=JobMatch)))
    if ids:
        db.execute(update(JobMatch).where(JobMatch.id.in_(ids)).values(scoring_started_at=now()))
    db.commit()
    return ids


def to_screen(user_id: int):
    """This user's matches that still need a screening score, saved ones first, then the newest postings."""
    return (select(JobMatch).join(Job)
            .where(JobMatch.user_id == user_id, JobMatch.score.is_(None),
                   JobMatch.status.notin_(["filtered", "skipped"]), Job.closed_at.is_(None),
                   JobMatch.score_attempts < get_settings().max_score_attempts, _unclaimed())
            .order_by((JobMatch.origin == "saved").desc(), Job.posted_at.desc().nulls_last(), JobMatch.id))


def to_analyze(user_id: int):
    return (select(JobMatch).where(
        JobMatch.user_id == user_id, JobMatch.analysis_requested_at.is_not(None),
        or_(JobMatch.analyzed_at.is_(None), JobMatch.analyzed_at < JobMatch.analysis_requested_at),
        JobMatch.score_attempts < get_settings().max_score_attempts, _unclaimed())
        .order_by(JobMatch.analysis_requested_at))


class StopRound(Exception):
    """A problem that affects every call (no API access, rate limit): stop and try again next round."""


def _score_one(db: Session, scorer, user: User, match: JobMatch, step: str, stamp: str) -> None:
    job = db.get(Job, match.job_id)
    run = scorer.full if step == "full" else scorer.screen
    error, stop = None, None
    result = None
    try:
        result = run(job.title, job.company, job.location, job.url, job.description)
    except anthropic.AuthenticationError:
        stop = "The Claude API key is missing or wrong."
    except (anthropic.RateLimitError, anthropic.APIConnectionError, anthropic.InternalServerError) as e:
        stop = f"Claude is busy or unreachable ({type(e).__name__}); trying again later."
    except anthropic.APIStatusError as e:
        error = f"The AI service returned an error ({e.status_code})."
    except Exception:
        log.exception("scoring %s for user %s failed", job.id, user.id)
        error = "Scoring failed; it will be tried again."

    if scorer.last_usage is not None:   # an answered call is billed even if its result is unusable
        log_call(db, user.id, job.id, step, scorer.last_usage)
    match.scoring_started_at = None
    if stop:
        db.commit()
        raise StopRound(stop)
    if error:
        match.score_attempts += 1
        match.score_error = error
    elif result is None:
        match.score_attempts = get_settings().max_score_attempts   # a refusal won't change on retry
        match.score_error = "The AI declined to score this posting."
    else:
        match.score, match.score_error, match.score_attempts = result["overall_score"], None, 0
        match.scored_with = stamp
        if step == "full":
            match.analysis, match.analyzed_at = result, now()
        else:
            match.verdict, match.scored_at = result, now()
    db.commit()


def _work_for_user(db: Session, user: User, query, step: str, estimate: float, report: "RoundReport") -> str | None:
    """Score up to one batch for this user, counting each finished job in `report` as it goes.
    Returns why it stopped early ("limit", "site_limit"), or None."""
    s = get_settings()
    if (block := spending_block(db, user, estimate)):
        return block
    ids = _claim(db, query, s.worker_batch_size)
    if not ids:
        return None
    resume = active_resume(db, user.id)
    profile = db.get(Profile, user.id)
    try:
        scorer = build_scorer(resume.text, profile)
    except anthropic.AnthropicError as e:   # e.g. no API key configured
        db.execute(update(JobMatch).where(JobMatch.id.in_(ids)).values(scoring_started_at=None))
        db.commit()
        raise StopRound(f"Can't reach Claude: {e}") from None
    stamp = fingerprint(resume.text, profile, model_name())
    reason = None
    try:
        for match_id in ids:
            if STOP.is_set() or (reason := spending_block(db, user, estimate)):
                break
            _score_one(db, scorer, user, db.get(JobMatch, match_id), step, stamp)
            if step == "full":
                report.analyzed += 1
            else:
                report.screened += 1
    finally:  # hand back anything not reached, so another round can take it
        db.execute(update(JobMatch).where(JobMatch.id.in_(ids), JobMatch.scoring_started_at.is_not(None))
                   .values(scoring_started_at=None))
        db.commit()
    return reason


@dataclass
class RoundReport:
    matched: int = 0
    analyzed: int = 0
    tailored: int = 0
    drafted: int = 0
    screened: int = 0
    stopped: str | None = None

    @property
    def busy(self) -> bool:
        return bool(self.matched or self.analyzed or self.tailored or self.drafted or self.screened)


def run_round(db: Session) -> RoundReport:
    report = RoundReport()
    s = get_settings()
    if s.scorer_mode == "off":
        report.stopped = "scoring is off (scorer_mode)"
        return report
    users = active_users(db)
    for user in users:
        profile = db.get(Profile, user.id)
        if profile is not None and needs_matching(db, profile):
            report.matched += match_user(db, user, profile)
            db.commit()
    try:
        for user in users:
            _work_for_user(db, user, to_analyze(user.id), "full", s.analysis_estimate_usd, report)
        # Tailorings the users asked for (they need the full analysis, so they come after it).
        from .tailoring import run_tailorings
        run_tailorings(db, users, report)
        from .drafting import run_drafts
        run_drafts(db, users, report)       # cover letters and answers the users asked for
        # Round robin: whoever was scored longest ago goes first.
        last_scored = {uid: t for uid, t in db.execute(
            select(JobMatch.user_id, func.max(JobMatch.scored_at)).group_by(JobMatch.user_id))}
        for user in sorted(users, key=lambda u: last_scored.get(u.id) or datetime.min.replace(tzinfo=timezone.utc)):
            if STOP.is_set():
                break
            _work_for_user(db, user, to_screen(user.id), "screen", s.call_estimate_usd, report)
    except StopRound as e:
        report.stopped = str(e)
    return report
