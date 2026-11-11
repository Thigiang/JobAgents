# Website build plan

JobAgents is becoming a multi-user website. The command-line tool (`main.py`) keeps working the whole time;
the website reuses its engine in `jobagent/`.

## How each stage works
1. Claude builds the stage and checks it runs locally.
2. Code walkthrough: Claude explains the files, and the user asks about anything.
3. The user picks the concepts from that stage they want to study.

## Decisions so far
- **Stack:** React (frontend) + FastAPI (backend) + PostgreSQL, background workers for scoring and tailoring, Stripe.
- **Resumes:** upload Word (.docx) or LaTeX. Download as Word, LaTeX or PDF. Same format as uploaded keeps the
  user's design; a different format uses our own clean, ATS-friendly template.
- **Pricing:** freemium plus a paid subscription. Free-tier limits and the price are not set yet.
- **Jobs:** one shared fetch into a jobs database; each user's filters run against it. Keep jobs for a cutoff
  (21 days for now) chosen later from data on how long postings stay open.
- **Applications:** the user always submits them. The site prepares; it never clicks Submit.
- **Quality first:** a cheaper model is used only if its output is as good as Opus's (Haiku failed this for screening).

## Folders
| Folder | What it holds |
|---|---|
| `jobagent/` | The engine: fetching, scoring, tailoring. Shared by the CLI and the website. |
| `main.py` | The command-line tool. |
| `backend/` | FastAPI server (Stage 1 onward). |
| `frontend/` | React app (Stage 3 onward). |
| `docker-compose.yml` | Services the website needs on your laptop (PostgreSQL now; more later). |
| `docs/` | Plans and notes. |

## Stages
| # | Stage | Done when |
|---|---|---|
| 0 | Setup | Work committed, folders laid out, PostgreSQL running locally |
| 1 | Backend + database | FastAPI with tables for users, jobs, postings, matches, resumes, costs; shared fetch; API docs page |
| 2 | Accounts + security | Sign up / log in; each user sees only their own data, proven by tests |
| 3 | Frontend | React site with login and a job list from the backend |
| 4 | Profile + resume | Search settings page; Word/LaTeX upload, stored securely |
| 5 | Scoring per user | Background scoring, per-user cost log, free-tier limits |
| 6 | Tailoring + downloads | Fact-checked tailoring; Word, LaTeX and PDF downloads |
| 7 | Apply kit | Per-job page with tailored resume, link and ready answers; user submits |
| 8 | Payments | Stripe subscription and free tier |
| 9 | Launch | Hosting, error tracking, automatic tests, privacy policy, delete-my-account |
| Later | Browser extension | Autofill on employer sites |

No paid Claude runs and nothing made public without the user's OK in chat.
