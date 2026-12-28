"""Database connection.

SQLite by default so the app runs with no setup. Set DATABASE_URL to a
PostgreSQL address for hosting, for example
postgresql+psycopg://user:password@host:5432/depositiq
"""
import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

_LOCAL_FILE = Path(__file__).resolve().parents[2] / "depositiq.db"      # in the project folder, wherever the app is started from


def _address(given: str | None) -> str:
    """The database address SQLAlchemy needs. Hosts hand out postgres:// or postgresql://; this app uses the psycopg driver."""
    if not given:
        return f"sqlite:///{_LOCAL_FILE.as_posix()}"
    for prefix in ("postgres://", "postgresql://"):
        if given.startswith(prefix):
            return "postgresql+psycopg://" + given[len(prefix):]
    return given


DATABASE_URL = _address(os.environ.get("DATABASE_URL"))

_connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=_connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_session():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
