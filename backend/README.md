# Backend (FastAPI)

The website's server. It stores boards, jobs, users and resumes in PostgreSQL, and runs the job engine
(`../jobagent/`, the same code the command-line tool uses).

Stage 1 (done): the shared job database and a read-only API.
Stage 2 (done): accounts (sign up, log in, log out, change password, delete account) and each user's saved jobs.
Stage 4 (done): each user's profile (search settings) and resume uploads.
Stage 5 (done): the worker matches jobs to each user and scores them with Claude, within spending limits.

## First-time setup
From the project folder, start the database (Docker Desktop must be open):
```bash
docker compose up -d
```
Then from this `backend/` folder:
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/alembic upgrade head          # create or update the tables
.venv/bin/python -m app.cli seed-boards # load the boards listed in ../config.toml
```

## Everyday commands (run from `backend/`)
| Command | What it does |
|---|---|
| `.venv/bin/python -m app.cli fetch` | Fetch every board into the database (free; about 10 minutes, mostly Workday) |
| `.venv/bin/uvicorn app.main:app --reload` | Start the API at http://127.0.0.1:8000 (docs page at `/docs`) |
| `.venv/bin/python -m app.worker` | Start the worker: matches and scores jobs for every user (Ctrl-C stops it) |
| `.venv/bin/python -m app.worker --once` | One round of matching and scoring, then stop |
| `.venv/bin/pytest` | Run the tests (uses a separate `jobagents_test` database; never calls Claude) |
| `.venv/bin/alembic revision --autogenerate -m "what changed"` | After editing `app/models.py`: write a migration |
| `.venv/bin/alembic upgrade head` | Apply migrations to the database |

## Files
| File | Purpose |
|---|---|
| `app/__init__.py` | Lets the backend import the shared engine in `../jobagent` |
| `app/config.py` | Settings from `../.env` (database address, 21-day cutoff, allowed websites, login rules) |
| `app/db.py` | Database connection and per-request sessions |
| `app/models.py` | The tables: boards, jobs, users, sessions, profiles, job_matches, resumes, api_calls |
| `app/fetching.py` | The shared fetch: saves every posting, marks missing ones closed |
| `app/cli.py` | `seed-boards` and `fetch` commands |
| `app/schemas.py` | The shape of each API response |
| `app/routes_jobs.py` | `/api/jobs`, `/api/jobs/{id}`, `/api/boards`, `/api/stats` |
| `app/security.py` | Password hashing (Argon2id) and login tokens |
| `app/ratelimit.py` | Blocks repeated failed logins |
| `app/auth.py` | `/api/auth/*`: sign up, log in, log out, me, change password, delete account; `current_user` |
| `app/routes_matches.py` | `/api/matches`: a user's matches and saved jobs with their scores; rescore, full analysis |
| `app/filters.py` | Each user's free job filters (the CLI's own filter code) and the "recent jobs" rule |
| `app/routes_profile.py` | `/api/profile`: search settings, and a preview count of matching jobs |
| `app/resume_files.py` | Checks uploaded resumes (.docx / .tex only) and reads their text |
| `app/storage.py` | Where uploaded files are kept: `../storage/`, one private folder per user (gitignored) |
| `app/scoring.py` | Matching and AI scoring for every user, with monthly and daily spending limits |
| `app/worker.py` | The background worker that runs scoring rounds |
| `app/routes_scoring.py` | `/api/scoring/status`: my AI credit and scoring progress |
| `app/routes_resumes.py` | `/api/resumes`: upload, list, read, download, choose the active one, delete |
| `app/main.py` | Creates the app; CSRF, CORS, upload-size and security headers; `/api/health`; `/` goes to the docs page |
| `migrations/` | Alembic migrations (database version history) |
| `tests/` | Tests for the fetch and the API |

## AI scoring and money

Scoring is controlled by `SCORER_MODE` in `../.env`:

| Mode | What happens |
|---|---|
| `off` (default) | Nothing is scored. Matches are still listed. |
| `fake` | Free made-up scores marked "Test score", for trying the website. |
| `live` | Real Claude calls (about $0.04 per job, more for a full analysis). Needs `ANTHROPIC_API_KEY`. |

Limits are checked before every call: `MONTHLY_BUDGET_FREE_USD` / `MONTHLY_BUDGET_PAID_USD` per user per month,
and `SITE_DAILY_BUDGET_USD` for the whole site. Only users seen in the last 14 days are scored.
Every call is logged in the `api_calls` table with its cost.
