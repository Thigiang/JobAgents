"""The background worker: matches and scores jobs for every user, separately from the web server, so a
page never waits for Claude. Start it from the backend/ folder:

    .venv/bin/python -m app.worker           # keep running (Ctrl-C to stop)
    .venv/bin/python -m app.worker --once    # one round, then stop

Nothing is spent unless scorer_mode is "fake" (free test scores) or "live" (real Claude calls) in ../.env.
"""
import argparse
import logging
import signal
import time

from .config import get_settings
from .db import SessionLocal
from .scoring import STOP, run_round

log = logging.getLogger("jobagents.worker")


def main():
    parser = argparse.ArgumentParser(description="Match and score jobs for every user.")
    parser.add_argument("--once", action="store_true", help="run one round, then stop")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")

    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True
        STOP.set()
        log.info("stopping after the current job…")

    signal.signal(signal.SIGTERM, stop)   # how hosting services ask a program to stop
    signal.signal(signal.SIGINT, stop)    # Ctrl-C

    s = get_settings()
    log.info("worker started: scorer_mode=%s, model=%s", s.scorer_mode, s.scoring_model)
    while not stopping:
        with SessionLocal() as db:
            report = run_round(db)
        if report.busy or report.stopped:
            log.info("matched %d, analyzed %d, tailored %d, drafted %d, screened %d%s", report.matched,
                     report.analyzed, report.tailored, report.drafted, report.screened,
                     f" (stopped: {report.stopped})" if report.stopped else "")
        if args.once:
            break
        if not report.busy:   # nothing to do: wait, but wake up quickly if asked to stop
            for _ in range(s.worker_sleep_seconds):
                if stopping:
                    break
                time.sleep(1)


if __name__ == "__main__":
    main()
