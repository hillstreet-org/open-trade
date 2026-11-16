"""Database engine, session factory and declarative base."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings


def _resolved_database_url() -> str:
    """Anchor a relative SQLite path to a fixed directory.

    Without this, ``sqlite+pysqlite:///./open_trade.db`` resolves against the
    process working directory. The migration step and the app process can then
    open *different* files, which shows up as "no such table" at runtime. When
    ``OPEN_TRADE_SQLITE_DIR`` is set, both always agree.
    """
    url = settings.database_url
    if not url.startswith("sqlite") or settings.sqlite_dir is None:
        return url
    prefix = "sqlite+pysqlite:///"
    if not url.startswith(prefix):
        return url
    raw_path = url[len(prefix) :]
    if raw_path.startswith("/") or raw_path == ":memory:":
        return url
    anchored = (settings.sqlite_dir / raw_path).resolve()
    anchored.parent.mkdir(parents=True, exist_ok=True)
    return f"{prefix}{anchored}"


class Base(DeclarativeBase):
    """Declarative base for every Open Trade table."""


def _engine_kwargs() -> dict[str, Any]:
    if settings.is_sqlite:
        # check_same_thread=False is required because FastAPI serves requests
        # from a thread pool; SQLite serialises writes itself.
        return {"connect_args": {"check_same_thread": False}}
    kwargs: dict[str, Any] = {
        "pool_size": settings.db_pool_size,
        "max_overflow": settings.db_max_overflow,
        "pool_pre_ping": True,
    }
    # Pin every connection to the configured schema. InsForge shares one
    # Postgres instance across projects, so Open Trade lives in its own schema
    # and must never resolve unqualified names against ``public``.
    if settings.db_schema:
        kwargs["connect_args"] = {"options": f"-csearch_path={settings.db_schema}"}
    return kwargs


engine: Engine = create_engine(
    _resolved_database_url(),
    echo=settings.db_echo,
    future=True,
    **_engine_kwargs(),
)

if settings.is_sqlite:

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _record) -> None:  # noqa: ANN001
        cursor = dbapi_connection.cursor()
        # WAL lets the scheduler write while requests read.
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped session."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def init_db() -> None:
    """Create tables directly.

    Used by tests and by ``--create-tables``; production uses Alembic so schema
    changes are versioned and reviewable.
    """
    from . import models  # noqa: F401 - register mappers

    Base.metadata.create_all(bind=engine)
