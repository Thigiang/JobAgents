"""Profile (search settings): saved per user, cleaned up on the way in, and filtering like the CLI."""
from datetime import date

import pytest

from app.models import Board, Job

PW = "correct horse battery"
DATA_ROLES = {
    "title_include": ["data analyst", "data scientist"],
    "title_exclude": ["senior", "lead"],
    "locations": ["remote", "san jose"],
    "us_only": True,
    "max_years_required": 3,
    "exclude_phd_required": True,
}


def user(make_client, email):
    c = make_client()
    assert c.post("/api/auth/signup", json={"email": email, "password": PW}).status_code == 201
    return c


@pytest.fixture
def jobs(db):
    b = Board(source="greenhouse", slug="acme", full_listing=True)
    db.add(b)
    db.flush()
    rows = [  # id, title, location, description
        (1, "Data Analyst", "San Jose, CA", "- 2+ years of experience with SQL"),
        (2, "Senior Data Analyst", "Remote", ""),                                     # title excluded
        (3, "Data Scientist", "Remote - India", ""),                                  # not US
        (4, "Data Scientist", "Indianapolis, IN; Remote", ""),                        # "India" is a whole word only
        (5, "Data Analyst", "New York, NY", ""),                                      # location not wanted
        (6, "Data Scientist", "Remote", "Requirements:\n- 5+ years of experience in ML"),  # too many years
        (7, "Data Scientist", "Remote", "Requirements:\n- PhD in Statistics"),        # PhD only
        (8, "Software Engineer", "Remote", ""),                                       # title not wanted
        (9, "Lead Generation Data Analyst", "Remote", ""),                            # "lead" here isn't seniority
    ]
    for n, title, location, description in rows:
        db.add(Job(id=f"greenhouse:acme:{n}", board_id=b.id, company="Acme", title=title, location=location,
                   description=description, url="https://x", posted_at=date.today()))
    db.commit()


def test_needs_a_login(client):
    assert client.get("/api/profile").status_code == 401
    assert client.put("/api/profile", json={}).status_code == 401
    assert client.post("/api/profile/preview", json={}).status_code == 401


def test_new_user_gets_empty_settings_then_saves(make_client):
    ana = user(make_client, "ana@example.com")
    empty = ana.get("/api/profile").json()
    assert empty["title_include"] == [] and empty["max_years_required"] is None and empty["updated_at"] is None

    saved = ana.put("/api/profile", json={**DATA_ROLES, "title_include": ["  Data Analyst ", "data analyst", "ML"],
                                          "preferences": "Entry level, Bay Area."})
    assert saved.status_code == 200
    body = ana.get("/api/profile").json()
    assert body["title_include"] == ["data analyst", "ml"]   # trimmed, lowercase, no repeats
    assert body["preferences"] == "Entry level, Bay Area." and body["updated_at"] is not None

    # Saving again replaces the settings (the same row, not a second one).
    assert ana.put("/api/profile", json={"title_include": ["statistician"]}).json()["title_include"] == ["statistician"]
    assert ana.get("/api/profile").json()["locations"] == []


@pytest.mark.parametrize("bad", [
    {"max_years_required": -1},
    {"max_years_required": 31},
    {"title_include": [""]},
    {"title_include": ["x" * 81]},
    {"title_include": ["a"] * 151},
    {"preferences": "x" * 4001},
])
def test_rejects_bad_settings(make_client, bad):
    assert user(make_client, "ana@example.com").put("/api/profile", json=bad).status_code == 422


def test_each_user_has_their_own_profile(make_client):
    ana, bo = user(make_client, "ana@example.com"), user(make_client, "bo@example.com")
    ana.put("/api/profile", json={"title_include": ["data analyst"], "facts": "Ana's private note"})
    assert bo.get("/api/profile").json()["facts"] == ""
    bo.put("/api/profile", json={"title_include": ["nurse"]})
    assert ana.get("/api/profile").json()["title_include"] == ["data analyst"]


def test_preview_filters_like_the_cli(make_client, jobs):
    ana = user(make_client, "ana@example.com")
    preview = ana.post("/api/profile/preview", json=DATA_ROLES).json()
    assert preview["open_jobs"] == 9
    assert sorted(j["id"] for j in preview["examples"]) == ["greenhouse:acme:1", "greenhouse:acme:4", "greenhouse:acme:9"]
    assert preview["matching"] == 3 and preview["blocked"] == 2   # jobs 6 (years) and 7 (PhD)
    assert ana.get("/api/profile").json()["title_include"] == []   # previewing saves nothing


def test_no_title_keywords_match_nothing(make_client, jobs):
    """Like the worker: without a job title, nothing is matched (otherwise every job would be, and scored)."""
    preview = user(make_client, "ana@example.com").post("/api/profile/preview", json={}).json()
    assert preview["matching"] == 0 and preview["open_jobs"] == 9


def test_job_list_fits_my_profile(make_client, client, jobs):
    ana = user(make_client, "ana@example.com")
    ana.put("/api/profile", json=DATA_ROLES)
    page = ana.get("/api/jobs?fits_profile=true&limit=2").json()
    assert page["total"] == 3 and len(page["items"]) == 2
    assert ana.get("/api/jobs?fits_profile=true&limit=2&offset=2").json()["items"][0]["id"] in {
        "greenhouse:acme:1", "greenhouse:acme:4", "greenhouse:acme:9"}
    assert client.get("/api/jobs?fits_profile=true").status_code == 401   # needs a login
    assert client.get("/api/jobs").json()["total"] == 9                   # the plain list stays public
