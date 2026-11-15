"""The production safety check: the real website refuses to start with settings that are fine on a laptop
but unsafe on the internet."""
import pytest

from app.config import Settings, UnsafeSettings, get_settings

SAFE = dict(environment="production", database_url="postgresql+psycopg://app:s3cret@db.abc.us-west-2.rds.amazonaws.com/jobagents",
            cookie_secure=True, allowed_origins=["https://jobagents.example"], public_url="https://jobagents.example",
            storage_backend="s3", s3_bucket="jobagents-files", renderer="docker")


def test_safe_production_settings_pass():
    assert Settings(**SAFE).problems() == []


@pytest.mark.parametrize("change, message", [
    ({"cookie_secure": False}, "COOKIE_SECURE"),
    ({"allowed_origins": ["http://jobagents.example"]}, "ALLOWED_ORIGINS"),
    ({"public_url": "http://localhost:5173"}, "PUBLIC_URL"),
    ({"storage_backend": "local"}, "STORAGE_BACKEND"),
    ({"renderer": "fake"}, "RENDERER"),
    ({"database_url": "postgresql+psycopg://jobagents:change-me@localhost:5432/jobagents"}, "DATABASE_URL"),
])
def test_each_unsafe_setting_is_caught(change, message):
    assert any(message in p for p in Settings(**{**SAFE, **change}).problems())


def test_unsafe_production_refuses_to_start(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    get_settings.cache_clear()
    try:
        with pytest.raises(UnsafeSettings, match="COOKIE_SECURE"):
            get_settings()
    finally:
        monkeypatch.delenv("ENVIRONMENT")
        get_settings.cache_clear()
        get_settings()


def test_development_is_not_checked():
    assert Settings(environment="development", database_url="postgresql+psycopg://x@localhost/x").problems() == []


def test_admin_password_reset(make_client, db):
    """No email yet, so the site owner resets forgotten passwords from the server."""
    from app.cli import reset_password
    c = make_client()
    assert c.post("/api/auth/signup", json={"email": "ana@example.com", "password": "first password 1"}).status_code == 201
    assert "logged out" in reset_password(db, " Ana@Example.com ", "second password 2")
    assert c.get("/api/auth/me").status_code == 401                         # old login ended
    fresh = make_client()
    assert fresh.post("/api/auth/login", json={"email": "ana@example.com", "password": "second password 2"}).status_code == 200
    with pytest.raises(SystemExit, match="at least"):
        reset_password(db, "ana@example.com", "short")
    with pytest.raises(SystemExit, match="No account"):
        reset_password(db, "nobody@example.com", "long enough password")
