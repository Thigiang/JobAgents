"""The shapes of the data the API sends back (JSON). FastAPI uses these to check responses and to
write the documentation page at /docs. They are deliberately separate from the tables in models.py,
so the API only ever shows the fields chosen here."""
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict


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
