"""Each user's free job filters. These are the same functions the command-line tool uses
(jobagent/sources.py), so a profile behaves exactly like the CLI's config.toml [search] section.

Free means no Claude call: plain text checks on the title, location and posting text. In Stage 5 only
jobs that pass these are sent to Claude for scoring, which keeps each user's AI cost down.
"""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from jobagent.sources import matches_filters, requirement_blockers

from .config import get_settings
from .models import Job, Profile
from .schemas import ProfileIn

# Used when "US only" is on: places outside the US that show up in "Remote" postings.
# Whole-word matches, so "India" doesn't drop "Indianapolis". Same list as the CLI's config.toml.
NON_US_LOCATIONS = [
    "india", "united kingdom", "london", "spain", "barcelona", "germany", "berlin", "france", "paris",
    "denmark", "copenhagen", "ireland", "netherlands", "portugal", "poland", "europe", "emea",
    "canada", "toronto", "vancouver", "mexico", "brazil", "argentina", "colombia", "costa rica", "latam",
    "australia", "singapore", "japan", "israel", "philippines", "apac",
    "slovakia", "czech", "hungary", "romania", "bulgaria", "serbia", "croatia", "ukraine", "italy", "milan",
    "sweden", "norway", "finland", "switzerland", "zurich", "belgium", "austria", "greece", "turkey",
    "china", "shanghai", "beijing", "hong kong", "korea", "seoul", "taiwan", "vietnam", "malaysia",
    "indonesia", "thailand", "new zealand", "south africa", "egypt", "dubai", "united arab emirates",
    "saudi arabia", "chile", "peru", "uruguay",
]
# Phrases containing an excluded word that aren't about seniority ("Lead Generation Analyst").
TITLE_EXCLUDE_EXCEPTIONS = ["lead generation"]


def recent(max_age_days: int):
    """Posted within max_age_days. Postings whose board gives no date count from when we first saw them."""
    cutoff_day = date.today() - timedelta(days=max_age_days)
    cutoff_time = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    return or_(Job.posted_at >= cutoff_day, and_(Job.posted_at.is_(None), Job.first_seen >= cutoff_time))


def search_settings(profile: Profile | ProfileIn) -> dict:
    """A profile in the shape the CLI's filter functions expect."""
    return {
        "title_include": profile.title_include,
        "title_exclude": profile.title_exclude,
        "title_exclude_exceptions": TITLE_EXCLUDE_EXCEPTIONS,
        "locations": profile.locations,
        "location_exclude": [*profile.location_exclude, *(NON_US_LOCATIONS if profile.us_only else [])],
        "max_years_required": profile.max_years_required,
        "exclude_phd_required": profile.exclude_phd_required,
    }


def check(job: Job, search: dict) -> str:
    """'match', 'filtered' (title or location) or 'blocked' (the posting asks for too much)."""
    if not matches_filters(job, search):  # needs only .title and .location, which a Job row has
        return "filtered"
    return "blocked" if requirement_blockers(job.description, search) else "match"


def open_jobs(db: Session, conditions=()) -> list[Job]:
    """Open postings within the site's cutoff, newest first."""
    query = (select(Job).where(recent(get_settings().job_max_age_days), Job.closed_at.is_(None), *conditions)
             .order_by(Job.posted_at.desc().nulls_last(), Job.first_seen.desc(), Job.id))
    return list(db.scalars(query))
