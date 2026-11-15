"""Backend commands, run from the backend/ folder:

    .venv/bin/python -m app.cli seed-boards        add boards from ../config.toml
    .venv/bin/python -m app.cli fetch              fetch every board (free; no Claude calls)
    .venv/bin/python -m app.cli fetch --source greenhouse
    .venv/bin/python -m app.cli fetch-loop         fetch now, then every 24 hours (the website's fetcher)
    .venv/bin/python -m app.cli reset-password someone@example.com
                                                   set a new password for a user who forgot theirs (the site
                                                   can't email yet); asks for it without showing it
"""
import argparse
import logging
import signal
import time

from .db import SessionLocal
from .fetching import fetch_all, seed_boards


def main():
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("seed-boards", help="add boards listed in config.toml")
    fetch = sub.add_parser("fetch", help="fetch every active board")
    fetch.add_argument("--source", action="append", help="only this source (repeatable)")
    loop = sub.add_parser("fetch-loop", help="fetch every board now and then every N hours, until stopped")
    loop.add_argument("--every-hours", type=float, default=24)
    reset = sub.add_parser("reset-password", help="set a new password for a user, and log them out everywhere")
    reset.add_argument("email")
    args = parser.parse_args()

    if args.command == "reset-password":
        import getpass
        password = getpass.getpass("New password (not shown): ")
        if password != getpass.getpass("Again: "):
            raise SystemExit("The two passwords differ; nothing changed.")
        with SessionLocal() as session:
            print(reset_password(session, args.email, password))
        return

    if args.command == "fetch-loop":
        fetch_loop(args.every_hours)
        return

    with SessionLocal() as session:
        if args.command == "seed-boards":
            print(f"Added {seed_boards(session)} board(s).")
        elif args.command == "fetch":
            start = time.time()
            results = fetch_all(session, sources=set(args.source) if args.source else None)
            ok = [r for r in results if not r.error]
            print(f"\n{len(ok)}/{len(results)} boards fetched in {time.time() - start:.0f}s: "
                  f"{sum(r.postings for r in ok)} postings, {sum(r.new for r in ok)} new, "
                  f"{sum(r.closed for r in ok)} closed, {len(results) - len(ok)} failed.")



def reset_password(session, email: str, password: str) -> str:
    """Give a user a new password (tell them privately, and ask them to change it after logging in)."""
    from sqlalchemy import delete, select

    from .models import User, UserSession
    from .security import MIN_PASSWORD_LENGTH, hash_password
    if len(password) < MIN_PASSWORD_LENGTH:
        raise SystemExit(f"Use at least {MIN_PASSWORD_LENGTH} characters; nothing changed.")
    user = session.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None:
        raise SystemExit("No account with that email; nothing changed.")
    user.password_hash = hash_password(password)
    session.execute(delete(UserSession).where(UserSession.user_id == user.id))   # log out everywhere
    session.commit()
    return f"New password set for {user.email}; they were logged out everywhere."


def fetch_loop(every_hours: float):
    """Runs on the server as its own small program: one shared fetch for every user, then wait. A failed
    fetch is logged and tried again at the next time; it never stops the loop."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    log = logging.getLogger("jobagents.fetcher")
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    while not stopping:
        start = time.time()
        try:
            with SessionLocal() as session:
                results = fetch_all(session)
            ok = [r for r in results if not r.error]
            log.info("fetched %d/%d boards in %.0fs: %d new postings, %d closed", len(ok), len(results),
                     time.time() - start, sum(r.new for r in ok), sum(r.closed for r in ok))
        except Exception:
            log.exception("fetch failed; trying again at the next scheduled time")
        wake = start + every_hours * 3600
        while not stopping and time.time() < wake:
            time.sleep(min(30, max(0, wake - time.time())))


if __name__ == "__main__":
    main()
