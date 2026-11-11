"""Settings, read from the project's .env file (and environment variables, which win)."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

from . import PROJECT_ROOT


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    database_url: str
    # Jobs posted longer ago than this are hidden from job lists (still stored, for measuring how long
    # postings stay open). 21 for now; to be chosen from that data later.
    job_max_age_days: int = 21


@lru_cache
def get_settings() -> Settings:
    return Settings()
