from __future__ import annotations

import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.database.models import Base

engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False} if settings.database_url.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

# SQLite allows one writer at a time. The incident state machine is driven from several places
# (telemetry ingest, background AI investigation, the supervisor loop), so every state-changing
# unit of work runs under this lock. Plenty fast for a single-tenant demo.
write_lock = threading.RLock()


def init_db() -> None:
    Base.metadata.create_all(engine)


@contextmanager
def unit_of_work() -> Iterator[Session]:
    """Locked, transactional session: commits on success, rolls back on error."""
    with write_lock:
        db = SessionLocal()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()


def get_db() -> Iterator[Session]:
    """FastAPI dependency for read-only request handlers."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def aware(dt: datetime | None) -> datetime | None:
    """SQLite drops tzinfo; normalise everything we read back to UTC-aware datetimes."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
