"""DB-001: optional PostgreSQL. URL handling and DDL always run; the live round trip needs TEST_DATABASE_URL."""
from __future__ import annotations

import os

import pytest
from sqlalchemy import create_engine, create_mock_engine, select

from app.config import normalize_database_url
from app.database.models import AuditLog, Base, Incident


@pytest.mark.parametrize("given, expected", [
    ("postgres://u:p@h:5432/db", "postgresql+psycopg://u:p@h:5432/db"),
    ("postgresql://u:p@h/db?sslmode=require", "postgresql+psycopg://u:p@h/db?sslmode=require"),
    ("postgresql+psycopg://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
    ("sqlite:////tmp/x.db", "sqlite:////tmp/x.db"),
])
def test_database_url_normalisation(given, expected):
    assert normalize_database_url(given) == expected


def test_empty_database_url_falls_back_to_sqlite():
    # render.yaml declares DATABASE_URL with sync: false, so it can exist but be empty.
    assert normalize_database_url("  ").startswith("sqlite:///")
    assert normalize_database_url("").endswith("sentinel.db")


def test_schema_compiles_for_postgresql():
    ddl: list[str] = []
    engine = create_mock_engine("postgresql+psycopg://", lambda sql, *a, **k: ddl.append(str(sql.compile(dialect=engine.dialect))))
    Base.metadata.create_all(engine, checkfirst=False)
    text = "\n".join(ddl)
    for table in Base.metadata.tables:
        assert f"CREATE TABLE {table}" in text
    assert "TIMESTAMP WITH TIME ZONE" in text and "JSON" in text


PG_URL = os.getenv("TEST_DATABASE_URL", "")


@pytest.mark.skipif(not PG_URL.startswith(("postgres://", "postgresql")), reason="TEST_DATABASE_URL (PostgreSQL) not set")
def test_postgres_round_trip_and_idempotent_schema():
    engine = create_engine(normalize_database_url(PG_URL), pool_pre_ping=True)
    Base.metadata.create_all(engine, checkfirst=True)
    Base.metadata.create_all(engine, checkfirst=True)  # second run must be a no-op
    from sqlalchemy.orm import Session
    with Session(engine) as db:
        inc = Incident(title="pg test", service="shopfront-api", severity="low", signals=[{"metric": "cpu", "value": 1.5}])
        db.add(inc)
        db.add(AuditLog(actor="test", action="pg_round_trip", target="/x", outcome="allowed"))
        db.commit()
        got = db.get(Incident, inc.id)
        assert got.signals == [{"metric": "cpu", "value": 1.5}] and got.detected_at.tzinfo is not None
        assert db.scalars(select(AuditLog).where(AuditLog.action == "pg_round_trip")).first()
        db.delete(got)
        db.commit()
    engine.dispose()
