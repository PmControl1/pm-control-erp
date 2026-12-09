"""AUD-107: PLATFORM_OWNER_USER_IDS was parsed all or nothing.

``uuid.UUID("")`` raises, and one failure dropped the whole list, so a trailing
comma, ``", "`` with an empty entry, or one mistyped ID beside the right one
left the installation with no owner: nobody could reach Settings > AI >
Workspace AI, and the deployment preflight refused to start Caddy. An entry
that is not a UUID can never match an account, so the right reading is to
honour the entries that are and say in the log that one was skipped.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import pytest

from app.modules.ai import workspace

OWNER = UUID("11111111-1111-4111-8111-111111111111")
SECOND = UUID("22222222-2222-4222-8222-222222222222")


def _admin(user_id: UUID) -> SimpleNamespace:
    return SimpleNamespace(id=user_id, role="admin", is_active=True, deleted_at=None)


@pytest.mark.parametrize(
    "raw",
    [
        f"{OWNER},",
        f",{OWNER}",
        f"{OWNER}, ,{SECOND}",
        f"{OWNER},,{SECOND}",
        f"{OWNER}\n{SECOND}",
        f"{OWNER} {SECOND}",
    ],
)
def test_empty_entries_and_whitespace_separators_are_not_entries(monkeypatch, raw: str) -> None:
    monkeypatch.setenv("PLATFORM_OWNER_USER_IDS", raw)
    assert OWNER in workspace.owner_user_ids()


async def test_the_owner_beside_a_mistyped_entry_is_still_the_owner(monkeypatch, caplog) -> None:
    monkeypatch.setenv("PLATFORM_OWNER_USER_IDS", f"{OWNER},2222222-typo")
    session = SimpleNamespace(get=AsyncMock(return_value=_admin(OWNER)))

    with caplog.at_level(logging.WARNING, logger=workspace.__name__):
        assert workspace.owner_user_ids() == {OWNER}
        assert await workspace.is_owner_user(session, OWNER)

    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("1 entry is not an account UUID" in w for w in warnings), warnings
    # Only a count: the mistyped text can be a fragment of a real ID.
    assert not any("2222222-typo" in w for w in warnings)


def test_the_warning_is_logged_once_per_configured_value(monkeypatch, caplog) -> None:
    monkeypatch.setenv("PLATFORM_OWNER_USER_IDS", f"{OWNER},one-more-typo")
    with caplog.at_level(logging.WARNING, logger=workspace.__name__):
        for _ in range(5):
            workspace.owner_user_ids()
    assert len([r for r in caplog.records if "PLATFORM_OWNER_USER_IDS" in r.getMessage()]) <= 1


def test_a_list_naming_no_account_still_grants_nobody(monkeypatch) -> None:
    monkeypatch.setenv("PLATFORM_OWNER_USER_IDS", " , not-a-uuid ,")
    assert workspace.owner_user_ids() == set()
