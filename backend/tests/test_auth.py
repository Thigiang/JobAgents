"""Accounts and security: each test tries something an attacker or a careless client might do."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

from app.auth import COOKIE_NAME, WRONG_LOGIN
from app.models import User, UserSession
from app.security import token_hash

PW = "correct horse battery"


def signup(client, email="ana@example.com", password=PW):
    return client.post("/api/auth/signup", json={"email": email, "password": password})


def login(client, email="ana@example.com", password=PW):
    return client.post("/api/auth/login", json={"email": email, "password": password})


# ---------------------------------------------------------------- sign up and log in

def test_signup_logs_in_with_a_safe_cookie(client, db):
    r = signup(client)
    assert r.status_code == 201
    assert r.json()["email"] == "ana@example.com" and "password" not in r.text and "hash" not in r.text
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Max-Age=2592000" in cookie
    assert client.get("/api/auth/me").json()["email"] == "ana@example.com"


def test_password_is_stored_only_as_an_argon2_hash(client, db):
    signup(client)
    stored = db.scalar(select(User.password_hash))
    assert stored.startswith("$argon2id$") and PW not in stored


def test_login_token_is_stored_only_as_a_hash(client, db):
    token = signup(client).cookies[COOKIE_NAME]
    stored = db.scalar(select(UserSession.token_hash))
    assert stored == token_hash(token) and stored != token


def test_email_is_case_insensitive(client):
    assert signup(client, email="  Ana@Example.COM ").json()["email"] == "ana@example.com"
    assert login(client, email="ANA@example.com").status_code == 200


def test_duplicate_signup_is_refused(client):
    signup(client)
    assert signup(client, email="ANA@example.com").status_code == 409


def test_weak_or_malformed_input_is_refused(client):
    assert signup(client, password="short").status_code == 422
    assert signup(client, password="x" * 129).status_code == 422
    assert signup(client, email="not-an-email").status_code == 422


def test_wrong_password_and_unknown_email_look_the_same(make_client):
    signup(make_client())
    a, b = login(make_client(), password="wrong password!"), login(make_client(), email="nobody@example.com")
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json() == {"detail": WRONG_LOGIN}


def test_private_endpoints_need_a_login(client):
    assert client.get("/api/auth/me").status_code == 401
    client.cookies.set(COOKIE_NAME, "made-up-token")
    assert client.get("/api/auth/me").status_code == 401


# ---------------------------------------------------------------- sessions

def test_logout_ends_the_session_for_good(client):
    token = signup(client).cookies[COOKIE_NAME]
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401
    client.cookies.set(COOKIE_NAME, token)  # replaying the old cookie must not work either
    assert client.get("/api/auth/me").status_code == 401


def test_expired_session_is_refused(client, db):
    signup(client)
    db.execute(update(UserSession).values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
    db.commit()
    assert client.get("/api/auth/me").status_code == 401


def test_repeated_failed_logins_are_blocked(make_client):
    signup(make_client())
    attacker = make_client()
    for _ in range(5):
        assert login(attacker, password="guess number x").status_code == 401
    assert login(attacker).status_code == 429          # even the right password, until the window passes
    signup(make_client(), email="bo@example.com")
    assert login(make_client(), email="bo@example.com").status_code == 200  # other accounts unaffected


# ---------------------------------------------------------------- change password, delete account

def test_change_password_logs_out_other_browsers(make_client):
    laptop, phone = make_client(), make_client()
    signup(laptop)
    login(phone)
    bad = laptop.post("/api/auth/change-password", json={"current_password": "nope", "new_password": "a new long password"})
    assert bad.status_code == 401
    ok = laptop.post("/api/auth/change-password", json={"current_password": PW, "new_password": "a new long password"})
    assert ok.status_code == 204
    assert laptop.get("/api/auth/me").status_code == 200   # this browser stays logged in
    assert phone.get("/api/auth/me").status_code == 401    # the other one is logged out
    assert login(make_client()).status_code == 401
    assert login(make_client(), password="a new long password").status_code == 200


def test_delete_account_removes_the_user_and_their_data(client, db):
    from app.models import Board, Job, JobMatch
    b = Board(source="greenhouse", slug="acme", full_listing=True)
    db.add(b)
    db.flush()
    db.add(Job(id="greenhouse:acme:1", board_id=b.id, company="Acme", title="Analyst", url="https://x"))
    db.commit()
    signup(client)
    client.post("/api/matches", json={"job_id": "greenhouse:acme:1"})

    assert client.request("DELETE", "/api/auth/me", json={"password": "wrong"}).status_code == 401
    assert client.request("DELETE", "/api/auth/me", json={"password": PW}).status_code == 204
    db.expire_all()
    assert db.scalar(select(User)) is None
    assert db.scalar(select(UserSession)) is None and db.scalar(select(JobMatch)) is None
    assert db.get(Job, "greenhouse:acme:1") is not None   # shared jobs stay
    assert client.get("/api/auth/me").status_code == 401
    assert login(client).status_code == 401


# ---------------------------------------------------------------- browser protections

def test_requests_from_other_websites_are_blocked(client):
    signup(client)
    evil = client.post("/api/auth/logout", headers={"Origin": "https://evil.example"})
    assert evil.status_code == 403 and client.get("/api/auth/me").status_code == 200
    ours = client.post("/api/auth/logout", headers={"Origin": "http://localhost:5173"})
    assert ours.status_code == 204


def test_same_site_requests_are_allowed(client):
    signup(client)
    assert client.post("/api/auth/logout", headers={"Origin": "http://testserver"}).status_code == 204


def test_cors_allows_only_our_frontend(client):
    def preflight(origin):
        return client.options("/api/auth/login", headers={"Origin": origin, "Access-Control-Request-Method": "POST"})
    ok = preflight("http://localhost:5173")
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert ok.headers.get("access-control-allow-credentials") == "true"
    assert "access-control-allow-origin" not in preflight("https://evil.example").headers


def test_security_headers_are_set(client):
    h = client.get("/api/health").headers
    assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY"
