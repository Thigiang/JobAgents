"""SQLite store for discovered jobs and their scores.

Job status flow: new -> scored -> (approved | skipped); approved -> tailored -> applied
                 (`add` puts hand-picked jobs in as new; `apply` marks a job applied once you submit)
                 new -> filtered  (no longer passes the search filters after they were tightened)
                 new -> closed    (the posting left its board before it was scored; back to new if it returns)
"""

import json
import sqlite3
from contextlib import contextmanager

from .sources import Job

DB_PATH = "jobs.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id          TEXT PRIMARY KEY,
    source      TEXT NOT NULL,
    company     TEXT NOT NULL,
    title       TEXT NOT NULL,
    location    TEXT,
    url         TEXT NOT NULL,
    description TEXT,
    status      TEXT NOT NULL DEFAULT 'new',
    score       INTEGER,
    verdict     TEXT,          -- JSON from the SCREEN pass
    analysis    TEXT,          -- JSON from the FULL pass (on demand)
    tailoring   TEXT,          -- JSON report from the tailoring stage
    applied_at  TIMESTAMP,
    posted_at   TEXT,          -- date the employer first posted it, if the board says
    first_seen  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    scored_at   TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);

-- One row per paid Claude call (or per tailoring/audit stage), kept even when the job is re-scored.
CREATE TABLE IF NOT EXISTS api_calls (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id      TEXT,
    step        TEXT NOT NULL,     -- screen | full | tailor | audit
    model       TEXT NOT NULL,
    input_tokens       INTEGER NOT NULL,
    output_tokens      INTEGER NOT NULL,
    cache_write_tokens INTEGER NOT NULL,
    cache_read_tokens  INTEGER NOT NULL,
    cost_usd    REAL,              -- NULL when the model's price is unknown
    at          TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Every posting seen on a fully fetched board (not only the ones matching the filters), to measure how
-- long postings stay open. A posting missing from a later fetch of its board is marked closed; it really
-- closed between last_seen and closed_at. Workday boards are only searched, not listed in full, so absence
-- there proves nothing and they are not tracked.
CREATE TABLE IF NOT EXISTS postings (
    id          TEXT PRIMARY KEY,  -- same id as in jobs
    board       TEXT NOT NULL,     -- "<source>:<slug>"
    posted_at   TEXT,              -- date the board says it was first posted, if it says
    first_seen  TIMESTAMP NOT NULL,
    last_seen   TIMESTAMP NOT NULL,
    closed_at   TIMESTAMP          -- first fetch it was missing from; NULL while still listed
);
CREATE INDEX IF NOT EXISTS idx_postings_board ON postings(board);
"""


@contextmanager
def connect(path: str = DB_PATH):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        columns = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)")}
        if "analysis" not in columns:  # databases created before the FULL pass existed
            conn.execute("ALTER TABLE jobs ADD COLUMN analysis TEXT")
        if "tailoring" not in columns:  # databases created before the tailoring stage existed
            conn.execute("ALTER TABLE jobs ADD COLUMN tailoring TEXT")
        if "posted_at" not in columns:  # databases created before posting dates were kept
            conn.execute("ALTER TABLE jobs ADD COLUMN posted_at TEXT")
        if "applied_at" not in columns:  # databases created before the applying stage existed
            conn.execute("ALTER TABLE jobs ADD COLUMN applied_at TIMESTAMP")
        yield conn
        conn.commit()
    finally:
        conn.close()


def insert_job(conn, job: Job) -> bool:
    """Insert a job if unseen. Returns True if it was new."""
    cur = conn.execute(
        """INSERT OR IGNORE INTO jobs (id, source, company, title, location, url, description, posted_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (job.id, job.source, job.company, job.title, job.location, job.url, job.description, job.posted or None),
    )
    if cur.rowcount == 0 and job.posted:  # already known: fill in the date for jobs saved before dates were kept
        conn.execute("UPDATE jobs SET posted_at = ? WHERE id = ? AND posted_at IS NULL", (job.posted, job.id))
    return cur.rowcount == 1


def jobs_with_status(conn, status: str, limit: int | None = None):
    sql = "SELECT * FROM jobs WHERE status = ? ORDER BY first_seen"
    params: tuple = (status,)
    if limit:
        sql += " LIMIT ?"
        params += (limit,)
    return conn.execute(sql, params).fetchall()


def save_score(conn, job_id: str, score: int, verdict: dict):
    conn.execute(
        """UPDATE jobs SET status = 'scored', score = ?, verdict = ?, scored_at = CURRENT_TIMESTAMP
           WHERE id = ?""",
        (score, json.dumps(verdict), job_id),
    )


def scored_jobs(conn, min_score: int):
    return conn.execute(
        "SELECT * FROM jobs WHERE status = 'scored' AND score >= ? ORDER BY score DESC",
        (min_score,),
    ).fetchall()


def set_status(conn, job_id: str, status: str) -> bool:
    cur = conn.execute("UPDATE jobs SET status = ? WHERE id = ?", (status, job_id))
    return cur.rowcount == 1


def save_analysis(conn, job_id: str, score: int, analysis: dict):
    """Store a FULL analysis; its score replaces the screening score."""
    conn.execute(
        "UPDATE jobs SET score = ?, analysis = ?, scored_at = CURRENT_TIMESTAMP WHERE id = ?",
        (score, json.dumps(analysis), job_id),
    )


def approved_without_analysis(conn):
    return conn.execute(
        "SELECT * FROM jobs WHERE status = 'approved' AND analysis IS NULL ORDER BY score DESC"
    ).fetchall()


def save_tailoring(conn, job_id: str, report: dict):
    status = "tailored" if report["decision"] == "tailor" else "approved"
    conn.execute("UPDATE jobs SET tailoring = ?, status = ? WHERE id = ?", (json.dumps(report), status, job_id))


def mark_applied(conn, job_id: str) -> bool:
    cur = conn.execute("UPDATE jobs SET status = 'applied', applied_at = CURRENT_TIMESTAMP WHERE id = ?", (job_id,))
    return cur.rowcount == 1


def log_call(conn, job_id: str | None, step: str, model: str, tokens: dict, cost: float | None):
    conn.execute(
        """INSERT INTO api_calls (job_id, step, model, input_tokens, output_tokens, cache_write_tokens,
                                  cache_read_tokens, cost_usd) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (job_id, step, model, tokens["in"], tokens["out"], tokens["cache_write"], tokens["cache_read"], cost),
    )


def cost_summary(conn):
    """Per step and model: number of calls, total and average cost, average tokens."""
    return conn.execute(
        """SELECT step, model, COUNT(*) AS calls, SUM(cost_usd) AS total, AVG(cost_usd) AS average,
                  AVG(input_tokens + cache_write_tokens + cache_read_tokens) AS avg_in, AVG(output_tokens) AS avg_out,
                  SUM(cost_usd IS NULL) AS unknown
           FROM api_calls GROUP BY step, model ORDER BY MIN(id)"""
    ).fetchall()


def record_board(conn, board: str, jobs: list[Job]) -> tuple[int, int, int]:
    """Record one complete listing of a board. Returns (new, closed, reopened) posting counts.

    Call it only with the board's full, successfully fetched list: any posting missing from it is marked closed.
    """
    now = conn.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0]
    known = {r["id"]: r["closed_at"] for r in conn.execute("SELECT id, closed_at FROM postings WHERE board = ?", (board,))}
    seen, new, reopened = set(), 0, 0
    for j in jobs:
        if j.id in seen:
            continue
        seen.add(j.id)
        if j.id in known:
            reopened += known[j.id] is not None
            conn.execute("""UPDATE postings SET last_seen = ?, closed_at = NULL, posted_at = COALESCE(posted_at, ?)
                            WHERE id = ?""", (now, j.posted or None, j.id))
        else:
            new += 1
            conn.execute("INSERT INTO postings (id, board, posted_at, first_seen, last_seen) VALUES (?, ?, ?, ?, ?)",
                         (j.id, board, j.posted or None, now, now))
    gone = [(now, i) for i, closed in known.items() if closed is None and i not in seen]
    conn.executemany("UPDATE postings SET closed_at = ? WHERE id = ?", gone)
    return new, len(gone), reopened


def sync_closed_jobs(conn) -> tuple[int, int]:
    """Unscored jobs whose posting closed become 'closed' (no point paying to score them), and come back
    to 'new' if the posting reappears. Returns (closed, reopened)."""
    closed = conn.execute("""UPDATE jobs SET status = 'closed' WHERE status = 'new'
                             AND id IN (SELECT id FROM postings WHERE closed_at IS NOT NULL)""").rowcount
    reopened = conn.execute("""UPDATE jobs SET status = 'new' WHERE status = 'closed'
                               AND id IN (SELECT id FROM postings WHERE closed_at IS NULL)""").rowcount
    return closed, reopened


def postings_for_lifetimes(conn):
    """Each tracked posting, with the date its board was first fetched (to spot postings already up then)."""
    return conn.execute(
        """SELECT p.*, b.first_fetch FROM postings p
           JOIN (SELECT board, MIN(first_seen) AS first_fetch FROM postings GROUP BY board) b USING (board)"""
    ).fetchall()
