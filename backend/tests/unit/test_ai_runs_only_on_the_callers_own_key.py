"""AI never runs on another user's key, and only the owner sets keys (AUD-042, AUD-043).

AUD-042: with Workspace AI unset, the project advisor read
``SELECT * FROM oe_ai_settings LIMIT 1`` and the match-elements image adapter
fell back to "any row with a usable key", so one member's questions ran on,
and were billed to, another member's personal key.

AUD-043: with Workspace AI unset, any editor could save personal keys and
self-hosted URLs (which the server then calls) and test them, and opening the
AI settings wrote a personal row for every user.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import encrypt_secret
from app.modules.ai import workspace
from app.modules.ai.models import AISettings
from app.modules.ai.schemas import AISettingsUpdate
from app.modules.ai.service import AIService
from app.modules.users.models import User
from tests._pg import transactional_session

OWNER_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")


@pytest.fixture(autouse=True)
def _no_workspace_ai(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(workspace, "_current", None)
    monkeypatch.setenv("PLATFORM_OWNER_USER_IDS", str(OWNER_ID))
    for var in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "OE_OPENAI_API_KEY", "OE_ANTHROPIC_API_KEY"):
        monkeypatch.delenv(var, raising=False)


@pytest_asyncio.fixture
async def session() -> AsyncIterator[AsyncSession]:
    async with transactional_session() as s:
        yield s


async def _user(session: AsyncSession, name: str, *, role: str = "editor", user_id: uuid.UUID | None = None) -> User:
    user = User(
        id=user_id or uuid.uuid4(),
        email=f"{name}-{uuid.uuid4().hex[:6]}@example.com",
        hashed_password="x",
        full_name=name,
        role=role,
    )
    session.add(user)
    await session.flush()
    return user


async def _with_key(session: AsyncSession, user: User) -> AISettings:
    row = AISettings(
        user_id=user.id, preferred_model="claude-sonnet", anthropic_api_key=encrypt_secret("sk-ant-theirs")
    )
    session.add(row)
    await session.flush()
    return row


@pytest.mark.asyncio
async def test_the_advisor_uses_the_callers_row_or_none(session: AsyncSession) -> None:
    from app.modules.project_intelligence.advisor import _get_ai_settings, _resolve_provider

    keyholder, colleague = await _user(session, "keyholder"), await _user(session, "colleague")
    theirs = await _with_key(session, keyholder)

    assert (await _get_ai_settings(session, str(keyholder.id))).id == theirs.id
    assert await _get_ai_settings(session, str(colleague.id)) is None
    assert await _get_ai_settings(session, None) is None
    # The colleague gets no provider at all, not the keyholder's.
    assert await _resolve_provider(session, str(colleague.id)) is None


@pytest.mark.asyncio
async def test_image_matching_never_borrows_a_colleagues_key(session: AsyncSession) -> None:
    from app.modules.match_elements.sources.image_adapter import ImageSourceAdapter

    keyholder, colleague = await _user(session, "keyholder"), await _user(session, "colleague")
    await _with_key(session, keyholder)
    adapter = ImageSourceAdapter(session, SimpleNamespace(created_by=colleague.id, metadata_={}))

    with patch("app.modules.ai.ai_client.call_ai", new=AsyncMock()) as call_ai:
        assert await adapter._extract_via_ai(b"\x89PNG\r\n\x1a\n", "image/png") == []
    call_ai.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["admin", "editor"])
async def test_only_the_owner_sets_or_tests_ai_without_workspace_ai(session: AsyncSession, role: str) -> None:
    from app.modules.ai.router import test_ai_connection

    staff = await _user(session, f"staff-{role}", role=role)
    service = AIService(session)
    with pytest.raises(HTTPException) as denied:
        await service.update_ai_settings(
            str(staff.id), AISettingsUpdate(anthropic_api_key="sk-ant-mine", preferred_model="claude-sonnet")
        )
    assert denied.value.status_code == 403
    with pytest.raises(HTTPException) as denied_test:
        await test_ai_connection({"provider": "ollama"}, str(staff.id), service)
    assert denied_test.value.status_code == 403
    assert await service.settings_repo.get_by_user_id(staff.id) is None


@pytest.mark.asyncio
async def test_the_owner_still_saves_settings(session: AsyncSession) -> None:
    owner = await _user(session, "owner", role="admin", user_id=OWNER_ID)
    saved = await AIService(session).update_ai_settings(str(owner.id), AISettingsUpdate(preferred_model="gpt-4o"))
    assert saved.preferred_model == "gpt-4o"


@pytest.mark.asyncio
async def test_opening_ai_settings_stores_nothing(session: AsyncSession) -> None:
    viewer = await _user(session, "viewer", role="viewer")
    service = AIService(session)
    first = await service.get_ai_settings(str(viewer.id))
    assert first.user_id == viewer.id
    assert await service.settings_repo.get_by_user_id(viewer.id) is None
    assert (await service.get_ai_settings(str(viewer.id))).id == first.id
