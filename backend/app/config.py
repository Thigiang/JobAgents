"""Settings, read from the project's .env file (and environment variables, which win)."""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

from . import PROJECT_ROOT


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    database_url: str
    # Jobs posted longer ago than this are hidden from job lists (still stored, for measuring how long
    # postings stay open). 21 for now; to be chosen from that data later.
    job_max_age_days: int = 21

    # ---- accounts and security (Stage 2)
    # Web pages allowed to call this API from a browser with the user's login cookie. The React app
    # runs on port 5173 while developing (Stage 3). Anything else is refused.
    allowed_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    session_days: int = 30            # a login lasts this long, then the user signs in again
    # Send the login cookie only over HTTPS. Must be true on the real website; false on the laptop,
    # where the site runs on plain http://localhost.
    cookie_secure: bool = False
    # Failed logins allowed per email (and, separately, per network address) in 15 minutes.
    login_attempts_per_email: int = 5
    login_attempts_per_ip: int = 20

    # ---- resumes (Stage 4)
    # Uploaded files are kept here, one private folder per user. Never inside a folder the web server
    # shows directly: files are only reachable through the logged-in API. At launch this moves to
    # cloud file storage (Stage 9).
    storage_dir: Path = PROJECT_ROOT / "storage"
    max_resume_bytes: int = 2 * 1024 * 1024   # 2 MB; real resumes are far smaller
    max_resumes_per_user: int = 5

    # ---- AI scoring (Stage 5)
    # The safety switch. "off": nothing is scored. "fake": made-up scores, free, for building and testing
    # the website. "live": real Claude calls, which cost money. Turned to "live" only on purpose.
    scorer_mode: Literal["off", "fake", "live"] = "off"
    scoring_model: str = "claude-opus-5-5"   # same as the CLI; a cheaper model only if it scores as well
    scoring_effort: str = "low"
    # AI credit in US dollars per calendar month (resets on the 1st). Beta (decided 2026-11-12): everything is
    # free and every user gets $3 a month. The Stripe plans from Stage 8 (free $1, Pro $19 with $15) come back
    # when payments_on is turned on: then set the free credit back to 1.00.
    monthly_budget_free_usd: float = 3.00
    monthly_budget_paid_usd: float = 15.00
    # Protects the site owner: all scoring stops for the day once the whole site has spent this much.
    site_daily_budget_usd: float = 10.00
    # Assumed cost of the next call when checking limits (a screen is ~$0.04, plus ~$0.06 the first time
    # in a batch), and of any call whose price is unknown.
    call_estimate_usd: float = 0.10
    analysis_estimate_usd: float = 0.20
    # Only score for people who logged in recently, so the site doesn't pay for accounts nobody uses.
    active_user_days: int = 14
    worker_batch_size: int = 10      # jobs scored per user in a row (they share one cached prompt)
    worker_sleep_seconds: int = 30   # pause when there is nothing to do
    max_score_attempts: int = 3      # give up on a job after this many failed calls

    # ---- tailoring and PDFs (Stage 6)
    # Tailoring uses the same scorer_mode switch: off, fake (free made-up edits) or live.
    tailoring_model: str = "claude-opus-5-5"
    audit_model: str = "claude-opus-5-5"     # the independent reviewer of the edits
    tailoring_effort: str = "medium"         # needs more care than scoring
    tailoring_max_revisions: int = 2         # extra rounds when edits fail checks or the resume runs long
    # Assumed cost when checking limits before starting: the CLI's real runs cost about $0.50 (tailoring
    # plus audit, with revisions).
    tailoring_estimate_usd: float = 0.60
    # ---- application answers (Stage 7): cover letters and answers to form questions, on request
    drafting_model: str = "claude-opus-5-5"
    drafting_effort: str = "medium"
    review_effort: str = "low"                # the independent reviewer of a draft
    drafting_max_revisions: int = 1           # one more round if the free checks find problems
    # Checked before starting: at most 2 drafting calls and 1 review call. The first live draft cost $0.29
    # with a revision ($0.13 + $0.08 + $0.09 for the review).
    drafting_estimate_usd: float = 0.35
    max_drafts_per_job: int = 10

    # How resumes become PDFs: "docker" (the locked-down sandbox, see app/render.py) or "fake" (no PDF,
    # a made-up page count; for tests).
    renderer: Literal["docker", "fake"] = "docker"
    render_image: str = "jobagents-render:1"
    render_timeout_seconds: int = 90
    fake_render_chars_per_page: int = 6000

    # ---- payments (Stage 8), with Stripe. Off for the beta: everything is free, no plan choice is shown,
    # and nothing about Stripe is reachable. Turning it on also needs the three Stripe values below.
    # Use test-mode keys (sk_test_..., whsec_...) until launch. They belong in .env, never in the code.
    payments_on: bool = False
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""      # checks that webhook calls really come from Stripe
    stripe_price_id: str = ""            # the Pro price (price_...), $19/month, made in the Stripe dashboard
    pro_price_label: str = "$19/month"   # shown on the plan page; must match the Stripe price
    public_url: str = "http://localhost:5173"   # where Stripe sends people back after checkout


@lru_cache
def get_settings() -> Settings:
    return Settings()
