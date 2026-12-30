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
Build the PDF sandbox once (about 2.4 GB; LaTeX and LibreOffice, used to make PDFs of tailored resumes):
```bash
docker build -t jobagents-render:1 render
```

## Everyday commands (run from `backend/`)
| Command | What it does |
|---|---|
| `.venv/bin/python -m app.cli fetch` | Fetch every board into the database (free; about 10 minutes, mostly Workday) |
| `.venv/bin/uvicorn app.main:app --reload` | Start the API at http://127.0.0.1:8000 (docs page at `/docs`) |
| `.venv/bin/python -m app.worker` | Start the worker: matches, scores and tailors for every user (Ctrl-C stops it) |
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
| `app/tailoring.py` | Tailors a user's resume to one job (the CLI's pipeline, the user's own file, logged costs) |
| `app/docx_resume.py` | Reads and edits Word resumes for tailoring, keeping their formatting |
| `app/render.py` | Makes PDFs inside the locked-down Docker sandbox (no network, no server files, time limits) |
| `app/routes_tailoring.py` | `/api/matches/{id}/tailor`, `/api/tailorings/*`: ask, follow, read changes, download, delete |
| `render/` | The sandbox image: `Dockerfile` and the `render.sh` it runs |
| `app/routes_apply.py` | `/api/applicant`, `/api/matches/{id}/kit`, drafts: the apply kit |
| `app/drafting.py` | Cover letters and answers to form questions: drafted, fact-checked, reviewed |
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

Tailored resumes use the same switch (`fake` makes free test tailorings that only move one bullet). A live
tailoring costs about $0.50 (up to 3 tailoring calls and 1 audit call, on Opus); it starts only if the user has
at least `TAILORING_ESTIMATE_USD` ($0.60) of credit left. The tailored file and its PDF are kept in `../storage/`.

## PDFs and the sandbox

Users' LaTeX and Word files are never compiled on the server itself. `app/render.py` starts a throwaway
container from `jobagents-render:1` for each PDF: no network, a read-only system, only that one file
visible, no Linux privileges, 1 GB of memory, 128 processes and a time limit. LaTeX also runs with
shell commands off and file access limited to its own folder. Set `RENDERER=fake` to skip Docker
(made-up page counts; the tests do this, apart from the ones marked for the sandbox).

## Apply kit

Each saved job has an apply kit (`/matches/{id}/apply` in the website): the employer's form link, the resume
to attach, the user's details and standard answers with copy buttons, optional AI drafts, and "I've applied".
The site never sends anything to an employer; the user submits the form.

Drafts (a cover letter, or an answer to a pasted form question) use the same `SCORER_MODE` switch and limits:
about $0.30 each (first live run: $0.29), at most 2 drafting calls and 1 review call, started only with `DRAFTING_ESTIMATE_USD` of
credit left. Claude writes from the resume and facts only and leaves `[placeholders]` for personal reasons.


## Payments (Stripe)

Beta (now): payments are off (`PAYMENTS_ON=false`), everything is free and each user gets $20 of AI credit a month.
Later, with payments on: free accounts get $1 of AI credit a month; Pro is $19/month with $15 of credit. Stripe runs the payment pages
(Checkout), the subscription and the billing page (customer portal); this server only gets signed webhooks.
With no Stripe keys in `../.env`, payments are off and the plan page says upgrading isn't available.

To try it in Stripe's test mode (no real money):
1. Create a Stripe account and switch to **Test mode**.
2. Products: add "JobAgents Pro", a recurring price of $19/month. Copy its `price_...` id.
3. Developers > API keys: copy the test secret key `sk_test_...`.
4. Settings > Billing > Customer portal: turn it on (lets users cancel and change cards).
5. Install the Stripe CLI and run `stripe listen --forward-to localhost:8000/api/billing/webhook`;
   it prints the webhook secret `whsec_...`.
6. Put the three values in `../.env` (see `.env.example`), restart the backend, and upgrade from the Account
   page with Stripe's test card 4242 4242 4242 4242.

Deleting an account cancels its subscription first; if Stripe can't be reached, the account is not deleted.
