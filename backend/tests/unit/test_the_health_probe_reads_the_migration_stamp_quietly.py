"""AUD-120: every /api/health call configured an Alembic migration context.

That logs "Context impl PostgresqlImpl." and "Will assume transactional DDL."
at INFO each time, and the probe runs every 30 seconds for the container
healthcheck alone, so the operator's log filled with them. The stamp is now
read with one SELECT and the answer is unchanged.
"""

from __future__ import annotations

import logging

import pytest
from sqlalchemy import create_engine, text


def _health_logs(caplog) -> tuple[dict, list[logging.LogRecord]]:
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app()
    # Not the context-manager form: the lifespan is not what is measured.
    client = TestClient(app)
    # The first probe parses the migration tree once for the process, and
    # importing Alembic for that announces its plugins. What must not happen
    # is a line on every probe after it.
    client.get("/api/health")
    with caplog.at_level(logging.INFO):
        caplog.clear()
        payload = client.get("/api/health").json()
    return payload, [r for r in caplog.records if r.name.startswith("alembic")]


def test_a_repeated_health_probe_writes_no_alembic_lines(caplog) -> None:
    payload, alembic_lines = _health_logs(caplog)

    assert "alembic_head_matches" in payload
    assert alembic_lines == [], [r.getMessage() for r in alembic_lines]


@pytest.fixture
def sqlite_conn():
    engine = create_engine("sqlite://")
    with engine.connect() as conn:
        yield conn
    engine.dispose()


def test_no_version_table_reads_as_no_revision(sqlite_conn) -> None:
    from app.main import database_alembic_revision

    assert database_alembic_revision(sqlite_conn) is None


def test_an_empty_version_table_reads_as_no_revision(sqlite_conn) -> None:
    from app.main import database_alembic_revision

    sqlite_conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(255) NOT NULL)"))
    assert database_alembic_revision(sqlite_conn) is None


def test_the_recorded_revision_is_returned(sqlite_conn) -> None:
    from app.main import database_alembic_revision

    sqlite_conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(255) NOT NULL)"))
    sqlite_conn.execute(text("INSERT INTO alembic_version VALUES ('synthetic_rev_0001')"))
    assert database_alembic_revision(sqlite_conn) == "synthetic_rev_0001"


def test_two_recorded_revisions_are_an_error_not_an_answer(sqlite_conn) -> None:
    """MigrationContext refuses a multi-head stamp too; the probe turns it into null."""
    from app.main import database_alembic_revision

    sqlite_conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(255) NOT NULL)"))
    sqlite_conn.execute(text("INSERT INTO alembic_version VALUES ('rev_a'), ('rev_b')"))
    with pytest.raises(RuntimeError):
        database_alembic_revision(sqlite_conn)
