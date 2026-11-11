"""The shared job fetch: one pass over every board, for all users at once.

Uses the same fetchers as the command-line tool (jobagent/sources.py). Unlike the CLI, every posting is
stored, not only the ones matching one person's filters; each user's filters are applied when they
look at jobs. Fetching is free (public board APIs); no Claude calls happen here.
"""
import tomllib
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from jobagent.sources import FETCHERS
from jobagent.sources import Job as Posting  # what a fetcher returns (a plain dataclass, not a table)

from . import PROJECT_ROOT
from .models import Board, Job

# Sources where one fetch lists every open posting, so a missing posting has closed.
FULL_LISTING_SOURCES = {"greenhouse", "lever", "ashby"}
CONFIG_PATH = PROJECT_ROOT / "config.toml"


@dataclass
class BoardResult:
    board: str
    postings: int = 0
    new: int = 0
    closed: int = 0
    reopened: int = 0
    error: str | None = None


def _read_config(path: Path = CONFIG_PATH) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def workday_search(config: dict | None = None) -> dict:
    """Workday boards hold thousands of postings and are searched by keyword, so the site only downloads
    titles in its field (data, analytics, ML, health data...). Seniority and location are NOT filtered
    here: those are each user's own choice."""
    config = config or _read_config()
    return {"title_include": config.get("search", {}).get("title_include", [])}


def seed_boards(session: Session, config: dict | None = None) -> int:
    """Add the boards listed in config.toml that aren't in the database yet. Returns how many were added."""
    config = config or _read_config()
    known = {(b.source, b.slug) for b in session.scalars(select(Board))}
    added = 0
    for entry in config.get("boards", []):
        key = (entry["source"], entry["slug"])
        if key in known:
            continue
        session.add(Board(source=key[0], slug=key[1], full_listing=key[0] in FULL_LISTING_SOURCES))
        known.add(key)
        added += 1
    session.commit()
    return added


def _posted(p: Posting) -> date | None:
    try:
        return date.fromisoformat(p.posted) if p.posted else None
    except ValueError:
        return None


def record_listing(session: Session, board: Board, postings: list[Posting], now: datetime) -> BoardResult:
    """Save one board's fetch: add new postings, refresh known ones, and mark missing ones closed."""
    result = BoardResult(board=f"{board.source}/{board.slug}", postings=len(postings))
    existing = {j.id: j for j in session.scalars(select(Job).where(Job.board_id == board.id))}
    seen = set()
    for p in postings:
        if p.id in seen:
            continue
        seen.add(p.id)
        job = existing.get(p.id)
        if job is None:
            session.add(Job(id=p.id, board_id=board.id, company=p.company, title=p.title, location=p.location,
                            url=p.url, description=p.description, posted_at=_posted(p),
                            first_seen=now, last_seen=now))
            result.new += 1
            continue
        if job.closed_at is not None:
            result.reopened += 1
            job.closed_at = None
        job.company, job.title, job.location, job.url = p.company, p.title, p.location, p.url
        job.description = p.description or job.description
        job.posted_at = job.posted_at or _posted(p)
        job.last_seen = now

    # An empty listing is more likely a glitch than every job closing at once, so nothing is closed then.
    if board.full_listing and postings:
        for job in existing.values():
            if job.id not in seen and job.closed_at is None:
                job.closed_at = now
                result.closed += 1

    board.last_fetched_at, board.last_count, board.last_error = now, len(postings), None
    return result


def fetch_board(session: Session, board: Board, fetchers=FETCHERS, search: dict | None = None) -> BoardResult:
    now = datetime.now(timezone.utc)
    try:
        postings = fetchers[board.source](board.slug, search if board.source == "workday" else {}, None)
    except Exception as e:  # one broken board must not stop the others
        session.rollback()
        board.last_fetched_at, board.last_error = now, f"{type(e).__name__}: {e}"[:1000]
        session.commit()
        return BoardResult(board=f"{board.source}/{board.slug}", error=board.last_error)
    result = record_listing(session, board, postings, now)
    session.commit()  # each board is saved on its own, so a later failure doesn't undo it
    return result


def fetch_all(session: Session, fetchers=FETCHERS, sources: set[str] | None = None, log=print) -> list[BoardResult]:
    search = workday_search()
    boards = session.scalars(select(Board).where(Board.active).order_by(Board.source, Board.slug)).all()
    results = []
    for board in boards:
        if sources and board.source not in sources:
            continue
        r = fetch_board(session, board, fetchers, search)
        results.append(r)
        if r.error:
            log(f"  ! {r.board}: {r.error}")
        else:
            extra = f", {r.reopened} reopened" if r.reopened else ""
            log(f"  {r.board}: {r.postings} postings, {r.new} new, {r.closed} closed{extra}")
    return results
