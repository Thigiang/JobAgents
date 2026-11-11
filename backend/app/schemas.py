"""The shapes of the data the API sends back (JSON). FastAPI uses these to check responses and to
write the documentation page at /docs. They are deliberately separate from the tables in models.py,
so the API only ever shows the fields chosen here."""
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from .security import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH


class JobSummary(BaseModel):
    """A job in a list: everything except the long description."""
    model_config = ConfigDict(from_attributes=True)  # can be built straight from a models.Job row

    id: str
    company: str
    title: str
    location: str
    url: str
    source: str
    posted_at: date | None
    first_seen: datetime
    closed_at: datetime | None


class JobDetail(JobSummary):
    description: str
    last_seen: datetime


class JobPage(BaseModel):
    total: int          # how many jobs match, across all pages
    limit: int
    offset: int
    items: list[JobSummary]


class BoardOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: str
    slug: str
    full_listing: bool
    active: bool
    last_fetched_at: datetime | None
    last_count: int | None
    last_error: str | None
    open_jobs: int


class Stats(BaseModel):
    boards: int
    boards_failing: int
    jobs_total: int
    jobs_open: int
    jobs_closed: int
    jobs_recent_open: int       # open and posted within job_max_age_days
    job_max_age_days: int
    last_fetch: datetime | None


# ---------------------------------------------------------------- accounts (Stage 2)

Password = Field(min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_LENGTH)


class _EmailIn(BaseModel):
    email: EmailStr

    @field_validator("email")
    @classmethod
    def lowercase(cls, v: str) -> str:
        return v.strip().lower()


class SignupIn(_EmailIn):
    password: str = Password


class LoginIn(_EmailIn):
    password: str = Field(max_length=MAX_PASSWORD_LENGTH)  # no minimum: old passwords must still be checkable


class PasswordChangeIn(BaseModel):
    current_password: str = Field(max_length=MAX_PASSWORD_LENGTH)
    new_password: str = Password


class PasswordConfirmIn(BaseModel):
    password: str = Field(max_length=MAX_PASSWORD_LENGTH)


class UserOut(BaseModel):
    """What the API ever shows about a user. Never the password hash."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    plan: str
    created_at: datetime


# ---------------------------------------------------------------- a user's saved jobs (Stage 2)

UserStatus = Literal["new", "approved", "skipped", "applied"]  # the statuses a user may set by hand


class MatchCreate(BaseModel):
    job_id: str


class MatchUpdate(BaseModel):
    status: UserStatus


class MatchOut(BaseModel):
    id: int
    status: str
    score: int | None
    created_at: datetime
    applied_at: datetime | None
    job: JobSummary
