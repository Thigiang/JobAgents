"""The shared fetch: new postings are added, missing ones closed, and failures don't stop other boards.
Fake fetchers stand in for the real job boards, so these tests make no network calls."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.fetching import fetch_all, fetch_board, record_listing, seed_boards
from app.models import Board, Job
from jobagent.sources import Job as Posting


def posting(n, posted="2026-11-01", source="greenhouse", slug="acme"):
    return Posting(f"{source}:{slug}:{n}", source, "Acme", f"Data Analyst {n}", "Remote", f"https://x/{n}", "desc", posted)


def board(db, source="greenhouse", slug="acme"):
    b = Board(source=source, slug=slug, full_listing=source != "workday")
    db.add(b)
    db.commit()
    return b


def jobs(db):
    return {j.id.rsplit(":", 1)[1]: j for j in db.scalars(select(Job))}


def test_new_postings_are_added(db):
    b = board(db)
    r = record_listing(db, b, [posting(1), posting(2)], datetime.now(timezone.utc))
    db.commit()
    assert (r.new, r.closed) == (2, 0)
    assert jobs(db)["1"].posted_at.isoformat() == "2026-11-01"
    assert b.last_count == 2 and b.last_error is None


def test_missing_posting_is_closed_and_comes_back_if_it_reappears(db):
    b = board(db)
    t0 = datetime.now(timezone.utc)
    record_listing(db, b, [posting(1), posting(2)], t0)
    r = record_listing(db, b, [posting(1)], t0 + timedelta(days=1))
    assert r.closed == 1
    assert jobs(db)["2"].closed_at == t0 + timedelta(days=1)
    assert jobs(db)["1"].closed_at is None and jobs(db)["1"].last_seen == t0 + timedelta(days=1)

    r = record_listing(db, b, [posting(1), posting(2)], t0 + timedelta(days=2))
    assert r.reopened == 1 and jobs(db)["2"].closed_at is None


def test_empty_listing_closes_nothing(db):
    b = board(db)
    t0 = datetime.now(timezone.utc)
    record_listing(db, b, [posting(1)], t0)
    r = record_listing(db, b, [], t0 + timedelta(days=1))
    assert r.closed == 0 and jobs(db)["1"].closed_at is None


def test_workday_never_closes_by_absence(db):
    b = board(db, source="workday", slug="t/wd1/s")
    t0 = datetime.now(timezone.utc)
    record_listing(db, b, [posting(1, source="workday", slug="t"), posting(2, source="workday", slug="t")], t0)
    r = record_listing(db, b, [posting(1, source="workday", slug="t")], t0 + timedelta(days=1))
    assert r.closed == 0 and all(j.closed_at is None for j in jobs(db).values())


def test_a_failing_board_is_recorded_and_the_rest_still_fetch(db):
    board(db, slug="broken")
    board(db, slug="acme")

    def fake_greenhouse(slug, search, max_days):
        if slug == "broken":
            raise RuntimeError("board answered 500")
        return [posting(1)]

    results = fetch_all(db, fetchers={"greenhouse": fake_greenhouse}, log=lambda *_: None)
    by_board = {r.board: r for r in results}
    assert "board answered 500" in by_board["greenhouse/broken"].error
    assert by_board["greenhouse/acme"].new == 1
    assert db.scalar(select(Board).where(Board.slug == "broken")).last_error.startswith("RuntimeError")


def test_only_workday_gets_the_title_search(db):
    seen = {}

    def recorder(name):
        def fetch(slug, search, max_days):
            seen[name] = search
            return []
        return fetch

    for src, slug in (("greenhouse", "acme"), ("workday", "t/wd1/s")):
        b = board(db, source=src, slug=slug)
        fetch_board(db, b, fetchers={src: recorder(src)}, search={"title_include": ["data"]})
    assert seen == {"greenhouse": {}, "workday": {"title_include": ["data"]}}


def test_seed_boards_adds_each_board_once(db):
    config = {"boards": [{"source": "greenhouse", "slug": "a"}, {"source": "workday", "slug": "t/wd1/s"}]}
    assert seed_boards(db, config) == 2
    assert seed_boards(db, config) == 0
    assert {(b.slug, b.full_listing) for b in db.scalars(select(Board))} == {("a", True), ("t/wd1/s", False)}
