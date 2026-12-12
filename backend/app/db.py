"""Database plumbing. SQLite by default, PostgreSQL by changing DATABASE_URL."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


_engine = None
_factory: sessionmaker | None = None


def engine():
    global _engine, _factory
    if _engine is None:
        url = get_settings().database_url
        if url.startswith("sqlite"):
            _engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

            @event.listens_for(_engine, "connect")
            def _pragmas(conn, _record):  # pragma: no cover - driver hook
                cur = conn.cursor()
                # WAL lets the SSE readers tail the log table while the
                # worker is writing to it.
                cur.execute("PRAGMA journal_mode=WAL")
                cur.execute("PRAGMA foreign_keys=ON")
                cur.close()
        else:
            _engine = create_engine(url, pool_pre_ping=True)
        _factory = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    return _engine


def init_db() -> None:
    from . import models  # noqa: F401  registers the tables

    Base.metadata.create_all(bind=engine())
    upgrade()


def upgrade() -> None:
    """In-place upgrades for databases created by an older version. Small
    enough that a migration tool would be more moving parts than changes.

    2.1: projects.cloud_id, and the roles student/instructor are now
    member/admin.
    """
    eng = engine()
    with eng.begin() as conn:
        columns = {c["name"] for c in inspect(conn).get_columns("projects")}
        if "cloud_id" not in columns:
            conn.execute(text("ALTER TABLE projects ADD COLUMN cloud_id VARCHAR"))
        conn.execute(text("UPDATE users SET role = 'member' WHERE role = 'student'"))
        conn.execute(text("UPDATE users SET role = 'admin' WHERE role = 'instructor'"))


@contextmanager
def session() -> Iterator[Session]:
    """Short-lived session for the worker and background loops."""
    engine()
    assert _factory is not None
    db = _factory()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_db() -> Iterator[Session]:
    """FastAPI dependency."""
    engine()
    assert _factory is not None
    db = _factory()
    try:
        yield db
    finally:
        db.close()


def reset_engine() -> None:
    global _engine, _factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _factory = None
