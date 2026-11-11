"""Backend commands, run from the backend/ folder:

    .venv/bin/python -m app.cli seed-boards        add boards from ../config.toml
    .venv/bin/python -m app.cli fetch              fetch every board (free; no Claude calls)
    .venv/bin/python -m app.cli fetch --source greenhouse
"""
import argparse
import time

from .db import SessionLocal
from .fetching import fetch_all, seed_boards


def main():
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("seed-boards", help="add boards listed in config.toml")
    fetch = sub.add_parser("fetch", help="fetch every active board")
    fetch.add_argument("--source", action="append", help="only this source (repeatable)")
    args = parser.parse_args()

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


if __name__ == "__main__":
    main()
