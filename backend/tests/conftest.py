"""Test setup. Tests run against a separate database, jobagents_test, so real data is never touched.
The tables are built with the real migrations, which also checks that the migrations work."""
import os
import re
import shutil
import tempfile
from pathlib import Path

from dotenv_reader import read_env  # small helper below

ENV = read_env(Path(__file__).resolve().parents[2] / ".env")
# Same server and login as the app, different database name.
# Uploaded files go to a throwaway folder, never the real storage folder.
STORAGE_DIR = Path(tempfile.mkdtemp(prefix="jobagents-test-storage-"))
os.environ["STORAGE_DIR"] = str(STORAGE_DIR)
# PDFs: a made-up page count, no Docker. Tests marked "sandbox" use the real sandbox when it is available.
os.environ["RENDERER"] = "fake"
os.environ["DATABASE_URL"] = re.sub(r"/[^/]+$", "/jobagents_test", os.environ.get("DATABASE_URL", ENV["DATABASE_URL"]))

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402

assert engine.url.database == "jobagents_test", "tests must never run against the real database"
from app.storage import get_store  # noqa: E402
assert get_store().root == STORAGE_DIR.resolve(), "tests must never touch real uploaded files"


@pytest.fixture(scope="session", autouse=True)
def migrated():
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    command.downgrade(cfg, "base")   # start from nothing...
    command.upgrade(cfg, "head")     # ...and build every table with the real migrations
    yield


@pytest.fixture
def db():
    with engine.begin() as conn:  # empty every table before each test
        conn.execute(text("TRUNCATE stripe_events, api_calls, application_drafts, applicant_details, tailored_resumes, resumes, profiles, job_matches, sessions, users, jobs, boards "
                          "RESTART IDENTITY CASCADE"))
    shutil.rmtree(STORAGE_DIR, ignore_errors=True)  # ...and every uploaded file
    with SessionLocal() as session:
        yield session


@pytest.fixture(autouse=True)
def no_failed_logins():
    from app.ratelimit import login_failures
    login_failures._failures.clear()  # each test starts with no failed logins


@pytest.fixture
def client(db):
    return TestClient(app)


@pytest.fixture
def make_client(db):
    """For tests with several users: each call gives a separate browser with its own cookies."""
    return lambda: TestClient(app)


@pytest.fixture(autouse=True)
def no_real_claude(monkeypatch):
    """No test may ever call the real Claude API (it costs money): creating a real client fails the test."""
    import jobagent.scorer

    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to create a real Claude client")
    monkeypatch.setattr(jobagent.scorer.anthropic, "Anthropic", refuse)


@pytest.fixture
def settings(monkeypatch):
    """Change settings for one test: settings(scorer_mode="fake", ...). Restored afterwards."""
    from app.config import get_settings

    def change(**values):
        for key, value in values.items():
            monkeypatch.setattr(get_settings(), key, value)
    return change
