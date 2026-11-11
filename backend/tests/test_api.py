"""The job API, called the way a browser would call it."""
from datetime import date, datetime, timedelta, timezone

from app.models import Board, Job

TODAY = date.today()


def add(db, n, title="Data Analyst", company="Acme", location="Remote", posted_days_ago=1, closed=False,
        source="greenhouse"):
    b = db.query(Board).filter_by(source=source, slug="acme").one_or_none()
    if b is None:
        b = Board(source=source, slug="acme", full_listing=True)
        db.add(b)
        db.flush()
    db.add(Job(id=f"{source}:acme:{n}", board_id=b.id, company=company, title=title, location=location,
               url=f"https://x/{n}", description=f"Description {n}",
               posted_at=TODAY - timedelta(days=posted_days_ago) if posted_days_ago is not None else None,
               closed_at=datetime.now(timezone.utc) if closed else None))
    db.commit()


def ids(response):
    assert response.status_code == 200, response.text
    return [j["id"].rsplit(":", 1)[1] for j in response.json()["items"]]


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok", "database": "ok"}


def test_default_list_hides_closed_and_old_postings(client, db):
    add(db, 1)
    add(db, 2, closed=True)
    add(db, 3, posted_days_ago=40)
    add(db, 4, posted_days_ago=None)  # no date from the board: counts from first seen (now)
    assert sorted(ids(client.get("/api/jobs"))) == ["1", "4"]
    assert sorted(ids(client.get("/api/jobs?include_closed=true"))) == ["1", "2", "4"]
    assert sorted(ids(client.get("/api/jobs?max_age_days=60"))) == ["1", "3", "4"]


def test_newest_first(client, db):
    add(db, 1, posted_days_ago=5)
    add(db, 2, posted_days_ago=1)
    assert ids(client.get("/api/jobs")) == ["2", "1"]


def test_every_search_word_must_match_title_or_company(client, db):
    add(db, 1, title="Data Analyst")
    add(db, 2, title="Data Engineer")
    add(db, 3, title="Analyst", company="DataCo")
    assert sorted(ids(client.get("/api/jobs?q=data analyst"))) == ["1", "3"]


def test_location_company_and_source_filters(client, db):
    add(db, 1, location="San Francisco, CA")
    add(db, 2, location="Remote", company="Beta Health")
    add(db, 3, source="lever")
    assert ids(client.get("/api/jobs?location=san francisco")) == ["1"]
    assert ids(client.get("/api/jobs?company=beta")) == ["2"]
    assert ids(client.get("/api/jobs?source=lever")) == ["3"]


def test_pagination_reports_the_full_total(client, db):
    for n in range(5):
        add(db, n, posted_days_ago=n)
    page = client.get("/api/jobs?limit=2&offset=2").json()
    assert page["total"] == 5 and len(page["items"]) == 2


def test_bad_parameters_are_rejected(client):
    assert client.get("/api/jobs?limit=1000").status_code == 422
    assert client.get("/api/jobs?max_age_days=0").status_code == 422


def test_job_detail_has_the_description(client, db):
    add(db, 7)
    r = client.get("/api/jobs/greenhouse:acme:7")
    assert r.status_code == 200 and r.json()["description"] == "Description 7"
    assert client.get("/api/jobs/greenhouse:acme:404").status_code == 404


def test_boards_and_stats(client, db):
    add(db, 1)
    add(db, 2, closed=True)
    boards = client.get("/api/boards").json()
    assert boards[0]["open_jobs"] == 1
    s = client.get("/api/stats").json()
    assert (s["jobs_total"], s["jobs_open"], s["jobs_closed"], s["jobs_recent_open"]) == (2, 1, 1, 1)
    assert s["job_max_age_days"] == 21
