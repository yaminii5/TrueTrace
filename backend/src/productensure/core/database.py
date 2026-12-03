"""SQLAlchemy 2.x Base (with global UTC timestamptz mapping) and engine/session helpers."""

import uuid
from collections.abc import Iterator
from datetime import datetime

from sqlalchemy import DateTime, Engine, create_engine
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from productensure.core.config import get_settings


class Base(DeclarativeBase):
    """Declarative base enforcing timezone-aware UTC timestamps and UUID v4 mapping globally."""

    type_annotation_map = {
        datetime: DateTime(timezone=True),
        uuid.UUID: PG_UUID(as_uuid=True),
    }


def build_engine(database_url: str, *, echo: bool = False) -> Engine:
    """Create a configured SQLAlchemy synchronous Engine using psycopg3."""
    return create_engine(
        database_url,
        echo=echo,
        pool_pre_ping=True,
        future=True,
    )


_app_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_app_engine() -> Engine:
    """Return cached runtime SQLAlchemy engine connected as pe_app."""
    global _app_engine
    if _app_engine is None:
        settings = get_settings()
        _app_engine = build_engine(settings.sync_app_database_url)
    return _app_engine


def get_session_factory() -> sessionmaker[Session]:
    """Return cached sessionmaker bound to the runtime pe_app engine."""
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_app_engine(),
            autoflush=False,
            expire_on_commit=False,
        )
    return _session_factory


def get_db() -> Iterator[Session]:
    """FastAPI dependency yielding a database session and rolling back on error."""
    session = get_session_factory()()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def reset_engine_cache() -> None:
    """Dispose cached engine/session factory (used when overriding config in tests)."""
    global _app_engine, _session_factory
    if _app_engine is not None:
        _app_engine.dispose()
    _app_engine = None
    _session_factory = None
