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
    """One user's relationship with one job: its score for them and how far they've taken it."""
    __tablename__ = "job_matches"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id"),
        CheckConstraint("status IN ('new','scored','approved','skipped','tailored','applied','closed','filtered')",
                        name="status_known"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="new", server_default="new")
    score: Mapped[int | None] = mapped_column(Integer)
    verdict: Mapped[dict | None] = mapped_column(JSONB)       # screening result
    analysis: Mapped[dict | None] = mapped_column(JSONB)      # full analysis, on demand
    tailoring: Mapped[dict | None] = mapped_column(JSONB)     # tailoring report
    created_at: Mapped[datetime] = _now()
    scored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Resume(Base):
    """An uploaded resume file. The file itself lives in file storage (Stage 4); this row points to it."""
    __tablename__ = "resumes"
    __table_args__ = (CheckConstraint("format IN ('docx','latex')", name="format_known"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(300))
    format: Mapped[str] = mapped_column(String(10))
    storage_key: Mapped[str] = mapped_column(String(500))    # where the file is stored
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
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
