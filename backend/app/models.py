"""Database tables.

Shared by everyone:  boards (company job boards we fetch) and jobs (every posting found on them).
Per user:            users, job_matches (a user's score and progress on one job), resumes, api_calls.

Each class is one table; each attribute is one column. Alembic (migrations/) turns changes to this file
into the SQL that updates the real database.
"""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String,
                        Text, UniqueConstraint, func)
from sqlalchemy import text as sql_text  # SQL snippets; "text" is also a column name below
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def _now():
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


# ---------------------------------------------------------------- shared

class Board(Base):
    """One company job board, e.g. Greenhouse board "natera"."""
    __tablename__ = "boards"
    __table_args__ = (UniqueConstraint("source", "slug"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(20))           # greenhouse | lever | ashby | workday
    slug: Mapped[str] = mapped_column(String(200))
    # True when one fetch returns every open posting, so a posting missing from a fetch has closed.
    # Workday is searched by keyword with a cap, so there a missing posting proves nothing.
    full_listing: Mapped[bool] = mapped_column(Boolean)
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    last_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_count: Mapped[int | None] = mapped_column(Integer)   # postings returned by the last fetch
    last_error: Mapped[str | None] = mapped_column(Text)      # why the last fetch failed, if it did

    jobs: Mapped[list["Job"]] = relationship(back_populates="board")


class Job(Base):
    """One posting. Every posting on a board is kept (not only ones matching someone's search),
    which also lets us measure how long postings stay open."""
    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_open_recent", "closed_at", "posted_at"),)

    id: Mapped[str] = mapped_column(String(300), primary_key=True)  # "<source>:<slug>:<posting id>", as in the CLI
    board_id: Mapped[int] = mapped_column(ForeignKey("boards.id", ondelete="CASCADE"), index=True)
    company: Mapped[str] = mapped_column(String(300))
    title: Mapped[str] = mapped_column(String(500))
    location: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, default="")
    posted_at: Mapped[date | None] = mapped_column(Date)      # when the board says it was posted
    first_seen: Mapped[datetime] = _now()
    last_seen: Mapped[datetime] = _now()
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # first fetch it was missing from

    board: Mapped[Board] = relationship(back_populates="jobs")


# ---------------------------------------------------------------- per user

class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("email = lower(email)", name="email_lowercase"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True)  # stored lowercase
    # Argon2id hash of the password, never the password itself. Even with the database, a hash can't be
    # turned back into the password; it can only be checked against a guess, slowly on purpose.
    password_hash: Mapped[str | None] = mapped_column(String(300))
    plan: Mapped[str] = mapped_column(String(20), default="free", server_default="free")  # free | paid
    created_at: Mapped[datetime] = _now()
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Last time they used the site (updated at most hourly). Scoring runs only for recent users.
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # ---- Pro subscription (Stage 8). Stripe keeps the card and the billing; we keep only these references,
    # updated from Stripe's signed webhooks. `plan` above is "paid" while the subscription is in good standing.
    stripe_customer_id: Mapped[str | None] = mapped_column(String(100), unique=True)
    stripe_subscription_id: Mapped[str | None] = mapped_column(String(100), unique=True)
    subscription_status: Mapped[str | None] = mapped_column(String(30))   # active, past_due, canceled...
    plan_renews_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # end of the paid period
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # When the newest Stripe event we applied was created: older events arriving late are ignored.
    subscription_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserSession(Base):
    """One login on one browser. The browser holds a random token in a cookie; only a hash of it is stored
    here, so a leaked database can't be used to log in. Logging out deletes the row."""
    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)  # SHA-256 of the cookie's token
    created_at: Mapped[datetime] = _now()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class JobMatch(Base):
    """One user's relationship with one job: its score for them and how far they've taken it.

    Rows are made two ways: the worker adds every open job that passes the user's filters (origin "auto"),
    and the user can save any job by hand (origin "saved"). The worker then scores them with Claude.
    """
    __tablename__ = "job_matches"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id"),
        CheckConstraint("status IN ('new','scored','approved','skipped','tailored','applied','closed','filtered')",
                        name="status_known"),
        CheckConstraint("origin IN ('auto','saved')", name="origin_known"),
        # The worker's question "what needs scoring?" is answered from this index.
        Index("ix_job_matches_to_score", "user_id", "created_at", postgresql_where=sql_text("score IS NULL")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    # new = to review, approved = saved, skipped, applied; filtered = an auto match that no longer passes the filters
    status: Mapped[str] = mapped_column(String(20), default="new", server_default="new")
    origin: Mapped[str] = mapped_column(String(10), default="saved", server_default="saved")
    score: Mapped[int | None] = mapped_column(Integer)
    verdict: Mapped[dict | None] = mapped_column(JSONB)       # screening result
    analysis: Mapped[dict | None] = mapped_column(JSONB)      # full analysis, on demand
    tailoring: Mapped[dict | None] = mapped_column(JSONB)     # tailoring report
    created_at: Mapped[datetime] = _now()
    scored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # ---- scoring progress (Stage 5)
    # Fingerprint of the resume text, facts, preferences and model a score was made with. When the user
    # changes any of them, old scores are marked out of date.
    scored_with: Mapped[str | None] = mapped_column(String(64))
    scoring_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # claimed by a worker
    score_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    score_error: Mapped[str | None] = mapped_column(Text)    # why the last attempt failed, shown to the user
    analysis_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    analyzed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Profile(Base):
    """A user's search settings: which jobs they want, and what the scorer should know about them.
    One row per user, created the first time they save the profile page."""
    __tablename__ = "profiles"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    # The same free filters as the command-line tool's config.toml [search] section. Lists of lowercase phrases.
    title_include: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    title_exclude: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    locations: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    location_exclude: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    us_only: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # adds a list of other countries
    max_years_required: Mapped[int | None] = mapped_column(Integer)
    exclude_phd_required: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Free text for the scorer: target roles, seniority, location needs (like [profile] preferences in the CLI).
    preferences: Mapped[str] = mapped_column(Text, default="", server_default="")
    # Confirmed facts not on the resume (like verified_supplemental_facts.md in the CLI).
    facts: Mapped[str] = mapped_column(Text, default="", server_default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now(), nullable=False)
    # When the worker last matched jobs to these settings. It matches again after the settings change
    # or new jobs arrive.
    matched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Resume(Base):
    """An uploaded resume. The file itself lives in file storage (app/storage.py); this row points to it
    and keeps the text read from it, which is what scoring and tailoring read."""
    __tablename__ = "resumes"
    __table_args__ = (
        CheckConstraint("format IN ('docx','latex')", name="format_known"),
        # At most one active resume per user, guaranteed by the database itself.
        Index("uq_resumes_one_active", "user_id", unique=True, postgresql_where=sql_text("is_active")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(300))      # the name it had on the user's computer
    format: Mapped[str] = mapped_column(String(10))
    storage_key: Mapped[str] = mapped_column(String(500))   # where the file is stored (a random name)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    text: Mapped[str] = mapped_column(Text, default="", server_default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")  # the one used for scoring
    uploaded_at: Mapped[datetime] = _now()


class ApiCall(Base):
    """One paid Claude call (or one tailoring/audit stage), kept even if the job is re-scored."""
    __tablename__ = "api_calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    job_id: Mapped[str | None] = mapped_column(String(300))
    step: Mapped[str] = mapped_column(String(20))             # screen | full | tailor | audit
    model: Mapped[str] = mapped_column(String(100))
    input_tokens: Mapped[int] = mapped_column(Integer)
    output_tokens: Mapped[int] = mapped_column(Integer)
    cache_write_tokens: Mapped[int] = mapped_column(Integer)
    cache_read_tokens: Mapped[int] = mapped_column(Integer)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 5))  # NULL when the model's price is unknown
    at: Mapped[datetime] = _now()


class TailoredResume(Base):
    """One tailoring of a user's resume for one of their matches: its progress, Claude's report (edits,
    audit, questions), and where the tailored file and its PDF are stored. Each request makes a new row,
    so earlier versions stay until the user deletes them."""
    __tablename__ = "tailored_resumes"
    __table_args__ = (
        CheckConstraint("status IN ('queued','running','done','skipped','failed')", name="tailoring_status_known"),
        # The worker's question "what is waiting to be tailored?" is answered from this index.
        Index("ix_tailored_resumes_waiting", "requested_at", postgresql_where=sql_text("status IN ('queued','running')")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("job_matches.id", ondelete="CASCADE"), index=True)
    resume_id: Mapped[int | None] = mapped_column(ForeignKey("resumes.id", ondelete="SET NULL"))
    format: Mapped[str] = mapped_column(String(10))           # latex | docx, the same as the resume used
    status: Mapped[str] = mapped_column(String(10), default="queued", server_default="queued")
    anyway: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # despite a must-have gap
    requested_at: Mapped[datetime] = _now()
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(Text)
    report: Mapped[dict | None] = mapped_column(JSONB)        # edits, audit, gaps, questions
    file_key: Mapped[str | None] = mapped_column(String(500))  # the tailored .tex or .docx
    pdf_key: Mapped[str | None] = mapped_column(String(500))
    pages: Mapped[int | None] = mapped_column(Integer)
    file_name: Mapped[str | None] = mapped_column(String(200))  # download name, without extension
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 5))
    test_only: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class ApplicantDetails(Base):
    """What a user types into every application form: contact details and standard answers. Shown only to
    them, on their apply kits, with copy buttons. Deleted with the account."""
    __tablename__ = "applicant_details"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    first_name: Mapped[str] = mapped_column(String(100), default="", server_default="")
    last_name: Mapped[str] = mapped_column(String(100), default="", server_default="")
    email: Mapped[str] = mapped_column(String(320), default="", server_default="")   # may differ from the login
    phone: Mapped[str] = mapped_column(String(50), default="", server_default="")
    location: Mapped[str] = mapped_column(String(200), default="", server_default="")
    linkedin: Mapped[str] = mapped_column(String(300), default="", server_default="")
    github: Mapped[str] = mapped_column(String(300), default="", server_default="")
    website: Mapped[str] = mapped_column(String(300), default="", server_default="")
    # Standard questions and the user's answers: [{"question": "...", "answer": "..."}]
    answers: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now(), nullable=False)


class ApplicationDraft(Base):
    """A cover letter or an answer to one application question, drafted by Claude on request from the user's
    resume and facts only, then checked and reviewed. The user edits and submits it themselves."""
    __tablename__ = "application_drafts"
    __table_args__ = (
        CheckConstraint("status IN ('queued','running','done','failed')", name="draft_status_known"),
        CheckConstraint("kind IN ('cover_letter','question')", name="draft_kind_known"),
        Index("ix_application_drafts_waiting", "requested_at", postgresql_where=sql_text("status IN ('queued','running')")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("job_matches.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    question: Mapped[str] = mapped_column(Text, default="", server_default="")   # the employer's question
    max_words: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="queued", server_default="queued")
    requested_at: Mapped[datetime] = _now()
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str | None] = mapped_column(Text)            # the final draft
    report: Mapped[dict | None] = mapped_column(JSONB)        # claims, placeholders, checks, review
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 5))
    test_only: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class StripeEvent(Base):
    """Stripe webhook events already handled. Stripe may send an event more than once; each is applied once."""
    __tablename__ = "stripe_events"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)   # Stripe's event id, evt_...
    type: Mapped[str] = mapped_column(String(100))
    received_at: Mapped[datetime] = _now()
