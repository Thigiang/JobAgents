"""Database connection: one engine for the app, and one session per request."""
from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings

engine = create_engine(get_settings().database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    """Parent class of every table (see models.py)."""


def get_db() -> Iterator[Session]:
    """FastAPI dependency: a database session that is closed when the request ends."""
    with SessionLocal() as session:
        yield session
