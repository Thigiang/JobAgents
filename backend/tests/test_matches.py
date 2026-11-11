"""Saved jobs: each user sees and changes only their own."""
import pytest

from app.models import Board, Job

PW = "correct horse battery"


@pytest.fixture
def jobs(db):
    b = Board(source="greenhouse", slug="acme", full_listing=True)
    db.add(b)
    db.flush()
    for n in (1, 2):
        db.add(Job(id=f"greenhouse:acme:{n}", board_id=b.id, company="Acme", title=f"Analyst {n}", url="https://x"))
    db.commit()


def user(make_client, email):
    c = make_client()
    assert c.post("/api/auth/signup", json={"email": email, "password": PW}).status_code == 201
    return c


def test_every_endpoint_needs_a_login(client):
    assert client.get("/api/matches").status_code == 401
    assert client.post("/api/matches", json={"job_id": "x"}).status_code == 401
    assert client.patch("/api/matches/1", json={"status": "approved"}).status_code == 401
    assert client.delete("/api/matches/1").status_code == 401


def test_save_list_update_remove(make_client, jobs):
    ana = user(make_client, "ana@example.com")
    saved = ana.post("/api/matches", json={"job_id": "greenhouse:acme:1"})
    assert saved.status_code == 201 and saved.json()["job"]["title"] == "Analyst 1"
    mid = saved.json()["id"]

    assert ana.post("/api/matches", json={"job_id": "greenhouse:acme:1"}).status_code == 409
    assert ana.post("/api/matches", json={"job_id": "greenhouse:acme:999"}).status_code == 404

    applied = ana.patch(f"/api/matches/{mid}", json={"status": "applied"}).json()
    assert applied["status"] == "applied" and applied["applied_at"] is not None
    assert ana.patch(f"/api/matches/{mid}", json={"status": "tailored"}).status_code == 422  # not settable by hand

    assert [m["id"] for m in ana.get("/api/matches?status=applied").json()] == [mid]
    assert ana.delete(f"/api/matches/{mid}").status_code == 204
    assert ana.get("/api/matches").json() == []


def test_users_cannot_see_or_touch_each_others_jobs(make_client, jobs):
    ana, bo = user(make_client, "ana@example.com"), user(make_client, "bo@example.com")
    mid = ana.post("/api/matches", json={"job_id": "greenhouse:acme:1"}).json()["id"]

    assert bo.get("/api/matches").json() == []
    # Someone else's item looks exactly like one that doesn't exist.
    assert bo.patch(f"/api/matches/{mid}", json={"status": "skipped"}).status_code == 404
    assert bo.delete(f"/api/matches/{mid}").status_code == 404
    assert bo.patch("/api/matches/99999", json={"status": "skipped"}).json() == \
        bo.patch(f"/api/matches/{mid}", json={"status": "skipped"}).json()

    still = ana.get("/api/matches").json()
    assert [(m["id"], m["status"]) for m in still] == [(mid, "approved")]  # saving by hand = "saved"

    # Both can save the same shared job, each in their own list.
    assert bo.post("/api/matches", json={"job_id": "greenhouse:acme:1"}).status_code == 201
    assert len(ana.get("/api/matches").json()) == len(bo.get("/api/matches").json()) == 1
