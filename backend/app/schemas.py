"""The shapes of the data the API sends back (JSON). FastAPI uses these to check responses and to
write the documentation page at /docs. They are deliberately separate from the tables in models.py,
so the API only ever shows the fields chosen here."""
import re
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator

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


ScoringState = Literal["waiting", "scored", "failed", "off"]


class MatchOut(BaseModel):
    id: int
    status: str
    origin: str                   # auto (picked by your filters) or saved (you saved it)
    score: int | None
    recommendation: str | None    # Strong match / Worth applying / Stretch application / Low priority
    summary: str | None           # one sentence from the AI
    scoring: ScoringState
    score_error: str | None
    stale: bool                   # scored with an older resume, facts or preferences
    test_only: bool               # a free test score, not made by AI
    has_analysis: bool
    analysis_pending: bool
    created_at: datetime
    scored_at: datetime | None
    applied_at: datetime | None
    job: JobSummary


class MatchDetail(MatchOut):
    verdict: dict | None          # the full screening result
    analysis: dict | None         # the full analysis, if asked for


class ScoringStatus(BaseModel):
    mode: Literal["off", "fake", "live"]
    plan: Literal["free", "paid"] = "free"
    payments_enabled: bool = False   # false in the beta: no upgrade offered
    spent_usd: float              # this month
    limit_usd: float
    resets_on: date
    waiting: int                  # matches not scored yet
    scored: int
    stale: int
    has_resume: bool
    has_profile: bool
    matching: bool                # settings or jobs changed; the worker will update the list shortly
    paused: Literal["off", "no_resume", "limit", "site_limit"] | None


# ---------------------------------------------------------------- profile and resumes (Stage 4)

# One search phrase: trimmed, lowercase, 1-80 characters.
Phrase = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, min_length=1, max_length=80)]
PhraseList = Annotated[list[Phrase], Field(max_length=150)]


class ProfileIn(BaseModel):
    """Search settings. The lists work like the command-line tool's config.toml [search] section."""
    title_include: PhraseList = Field(default_factory=list, description="Keep a job if its title contains ANY of these")
    title_exclude: PhraseList = Field(default_factory=list, description="...and NONE of these (whole words)")
    locations: PhraseList = Field(default_factory=list, description="Location must contain ANY of these; empty = anywhere")
    location_exclude: PhraseList = Field(default_factory=list, description="...and NONE of these (whole words)")
    us_only: bool = Field(False, description="Also leave out locations in other countries")
    max_years_required: int | None = Field(None, ge=0, le=30, description="Skip jobs asking for more years than this")
    exclude_phd_required: bool = Field(False, description="Skip jobs that require a PhD")
    preferences: str = Field("", max_length=4000, description="Free text for the scorer: target roles, seniority, location needs")
    facts: str = Field("", max_length=20000, description="Confirmed facts that aren't on the resume")

    @field_validator("title_include", "title_exclude", "locations", "location_exclude")
    @classmethod
    def _unique(cls, phrases: list[str]) -> list[str]:
        return list(dict.fromkeys(phrases))  # drop repeats, keep the order


class ProfileOut(ProfileIn):
    updated_at: datetime | None = None


class FilterPreview(BaseModel):
    open_jobs: int        # open postings within the site's cutoff
    matching: int         # of those, how many pass every filter
    blocked: int          # passed title and location, but the posting asks for too many years or a PhD
    examples: list[JobSummary]


class ResumeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    filename: str
    format: str
    size_bytes: int
    is_active: bool
    uploaded_at: datetime


class ResumeDetail(ResumeOut):
    text: str             # what the AI will read


# ---- tailored resumes (Stage 6)

class TailorRequest(BaseModel):
    anyway: bool = Field(False, description="Tailor even though the analysis found a must-have requirement missing")


class TailoringOut(BaseModel):
    id: int
    match_id: int
    format: Literal["latex", "docx"]
    status: Literal["queued", "running", "done", "skipped", "failed"]
    # Why a queued tailoring hasn't started: "analysis" (the full analysis comes first), "limit" (monthly AI
    # credit used), "site_limit", "off" (AI is turned off), or None (it's next in line).
    waiting_for: Literal["analysis", "limit", "site_limit", "off"] | None
    anyway: bool
    requested_at: datetime
    finished_at: datetime | None
    error: str | None
    pages: int | None
    file_name: str | None
    has_file: bool
    has_pdf: bool
    cost_usd: float | None
    test_only: bool
    report: dict | None   # edits with their original wording, audit, gaps, questions


# ---- apply kit (Stage 7)

Line = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]


class StandardAnswer(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    answer: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""


DEFAULT_QUESTIONS = ["Authorized to work in the US", "Need visa sponsorship now or in future", "Earliest start date",
                     "Willing to relocate"]


class ApplicantIn(BaseModel):
    """What goes into every application form. Shown only to you, as text with copy buttons."""
    first_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = ""
    last_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = ""
    email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=320)] = ""
    phone: Annotated[str, StringConstraints(strip_whitespace=True, max_length=50)] = ""
    location: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""
    linkedin: Line = ""
    github: Line = ""
    website: Line = ""
    answers: list[StandardAnswer] = Field(default_factory=list, max_length=30)

    @field_validator("email")
    @classmethod
    def email_or_empty(cls, v: str) -> str:
        if v and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
            raise ValueError("Enter a valid email address, or leave it empty")
        return v


class ApplicantOut(ApplicantIn):
    updated_at: datetime | None = None


class DraftRequest(BaseModel):
    kind: Literal["cover_letter", "question"]
    question: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""
    max_words: int | None = Field(None, ge=50, le=500, description="Default: 250 for a cover letter, 150 for an answer")


class DraftOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    match_id: int
    kind: Literal["cover_letter", "question"]
    question: str
    max_words: int
    status: Literal["queued", "running", "done", "failed"]
    waiting_for: Literal["limit", "site_limit", "off"] | None = None
    requested_at: datetime
    finished_at: datetime | None
    error: str | None
    text: str | None
    report: dict | None   # claims with evidence, placeholders, checks, the review
    cost_usd: float | None
    test_only: bool


class ApplyKit(BaseModel):
    match_id: int
    status: str
    applied_at: datetime | None
    job: JobSummary
    apply_url: str            # the page with the form (Lever and Ashby keep it on a sub-page)
    ai_mode: Literal["off", "fake", "live"]
    resume: ResumeOut | None  # the active resume, if not tailored
    tailoring: TailoringOut | None   # the newest finished tailored resume for this job
    applicant: ApplicantOut
    drafts: list[DraftOut]


# ---- plans and payments (Stage 8)

class BillingOut(BaseModel):
    plan: Literal["free", "paid"]
    status: str | None              # Stripe's subscription status: active, past_due, canceled...
    renews_at: datetime | None      # end of the current paid period
    cancel_at_period_end: bool      # cancelled, but Pro until renews_at
    payments_enabled: bool          # false until the site's Stripe keys are set
    free_credit_usd: float
    pro_credit_usd: float
    pro_price: str
    can_manage: bool                # has a Stripe customer (so the billing portal can open)


class RedirectOut(BaseModel):
    url: str                        # a Stripe page to send the browser to
