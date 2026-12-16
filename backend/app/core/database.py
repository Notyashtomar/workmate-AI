"""SQLAlchemy session management.

PostgreSQL is the deployment database. If it cannot be reached in development,
startup uses a local SQLite file and reports that fallback on the status API.
Production refuses to start without the configured database.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


def _ensure_sqlite_directory(url: str) -> None:
    if not url.startswith("sqlite") or ":memory:" in url or "mode=memory" in url:
        return
    raw = url.split("///", 1)[-1].split("?", 1)[0]
    if raw.startswith("file:"):
        raw = raw[5:]
    parent = Path(raw).parent
    if str(parent) not in {"", "."}:
        parent.mkdir(parents=True, exist_ok=True)


def _engine_for(url: str) -> Engine:
    _ensure_sqlite_directory(url)
    kwargs: dict = {"future": True, "pool_pre_ping": True}
    if url.startswith("postgresql"):
        kwargs["connect_args"] = {"connect_timeout": 3}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        kwargs["pool_pre_ping"] = False
        if ":memory:" in url or "mode=memory" in url:
            kwargs["poolclass"] = StaticPool
    return create_engine(url, **kwargs)


def _connectable(engine: Engine) -> bool:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except Exception:
        logger.warning("Database connection failed for %s", engine.url.render_as_string(hide_password=True), exc_info=True)
        engine.dispose()
        return False


def _build_engine() -> tuple[Engine, str, bool]:
    settings = get_settings()
    configured = settings.database_url
    if settings.environment == "test":
        engine = _engine_for(configured)
        return engine, configured, False
    engine = _engine_for(configured)
    if _connectable(engine):
        return engine, configured, False
    if settings.environment == "production" or configured.startswith("sqlite"):
        raise RuntimeError(
            f"Cannot connect to the configured database ({engine.url.render_as_string(hide_password=True)})."
        )
    fallback = f"sqlite+pysqlite:///{(settings.storage_path / 'workmate.db').as_posix()}"
    logger.warning(
        "PostgreSQL is not reachable. Development will use SQLite at %s. "
        "Start Docker Compose for the PostgreSQL and Redis deployment.",
        fallback,
    )
    settings.storage_path.mkdir(parents=True, exist_ok=True)
    return _engine_for(fallback), fallback, True


engine, resolved_database_url, database_fallback = _build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


@event.listens_for(Engine, "connect")
def _sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
    if "sqlite" not in dbapi_connection.__class__.__module__:
        return
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def get_db() -> Iterator[Session]:
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
