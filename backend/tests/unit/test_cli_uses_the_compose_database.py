"""A CLI command in the Compose container uses the Compose database (AUD-014).

The Compose files give the app its database in parts (``OE_DB_HOST``,
``OE_DB_PASSWORD`` and the rest), which ``Settings`` assembles into the URL.
``docker compose exec app python -m app.cli promote-admin ...``, the command the
deployment README gives for the first administrator, starts a new process with
those parts and no ``DATABASE_URL``. ``embedded_pg.is_requested()`` looked at
``DATABASE_URL`` alone, so the command booted a second, empty embedded cluster
under ``/data/pgdata`` and failed on a missing table.
"""

from __future__ import annotations

import pytest

from app.config import Settings
from app.core import embedded_pg

_DB_VARS = (
    "DATABASE_URL",
    "DATABASE_SYNC_URL",
    "OE_USE_EMBEDDED_PG",
    "OE_DB_HOST",
    "OE_DB_PORT",
    "OE_DB_USER",
    "OE_DB_NAME",
    "OE_DB_PASSWORD",
)


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in _DB_VARS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def _compose_parts(env: pytest.MonkeyPatch) -> None:
    # As deploy/pmpm/docker-compose.yml sets them; the password is synthetic.
    env.setenv("OE_DB_HOST", "postgres")
    env.setenv("OE_DB_PORT", "5432")
    env.setenv("OE_DB_USER", "oe")
    env.setenv("OE_DB_NAME", "openestimate")
    env.setenv("OE_DB_PASSWORD", "synthetic-pa@ss-aud-014")


def test_the_compose_parts_mean_the_compose_database(clean_env: pytest.MonkeyPatch) -> None:
    _compose_parts(clean_env)
    assert embedded_pg.is_requested() is False
    settings = Settings()
    assert settings.database_url.startswith("postgresql+asyncpg://oe:")
    assert "@postgres:5432/openestimate" in settings.database_url


def test_a_sync_url_alone_is_an_external_database(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("DATABASE_SYNC_URL", "postgresql://oe:x@db.internal:5432/oe")
    assert embedded_pg.is_requested() is False


def test_nothing_configured_still_means_embedded(clean_env: pytest.MonkeyPatch) -> None:
    assert embedded_pg.is_requested() is True


def test_a_host_without_a_password_is_not_a_database(clean_env: pytest.MonkeyPatch) -> None:
    """Settings builds no URL without the password, so neither does this."""
    clean_env.setenv("OE_DB_HOST", "postgres")
    assert embedded_pg.is_requested() is True


def test_an_explicit_embedded_flag_still_wins(clean_env: pytest.MonkeyPatch) -> None:
    _compose_parts(clean_env)
    clean_env.setenv("OE_USE_EMBEDDED_PG", "1")
    assert embedded_pg.is_requested() is True
