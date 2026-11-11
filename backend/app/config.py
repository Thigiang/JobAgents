"""Settings, read from the project's .env file (and environment variables, which win)."""
from functools import lru_cache
from pathlib import Path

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


@lru_cache
def get_settings() -> Settings:
    return Settings()
