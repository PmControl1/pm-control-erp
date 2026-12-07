"""A failed BOQ copilot call never shows the provider's error text (AUD-044).

The copilot caught every exception and stored ``f"The AI request did not
complete: {exc}"`` as the assistant turn, which every member on the position
then read: the hidden workspace provider's name, its key error, anything.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from app.modules.ai import workspace
from app.modules.boq import copilot_service
from app.modules.boq.copilot_service import BOQCopilotService

SECRET_ERROR = "deepseek returned 401: invalid api key sk-ds-PRIVATE-123 for model deepseek-chat"


async def _turn(exc: Exception) -> str:
    service = BOQCopilotService(SimpleNamespace(commit=AsyncMock()))
    stored: list[str] = []

    async def _persist(**kwargs: Any) -> Any:
        stored.append(kwargs["content"])
        return SimpleNamespace(**kwargs)

    position = SimpleNamespace(id=uuid.uuid4(), boq_id=uuid.uuid4())
    with (
        patch.object(service, "_load_position_scoped", new=AsyncMock(return_value=position)),
        patch.object(service, "_load_project", new=AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4()))),
        patch.object(service, "_load_siblings", new=AsyncMock(return_value=[])),
        patch.object(service, "_persist", new=_persist),
        patch.object(service, "_to_message_out", new=lambda row: None),
        patch.object(copilot_service, "CopilotChatResponse", new=lambda **kw: kw),
        patch.object(copilot_service, "_ground_candidates", new=AsyncMock(return_value=[])),
        patch.object(copilot_service, "_build_user_prompt", new=lambda **_: "prompt"),
        patch("app.modules.ai.ai_client.resolve_provider_key_model", new=lambda _s: ("deepseek", "k", None)),
        patch("app.modules.ai.ai_client.call_ai", new=AsyncMock(side_effect=exc)),
    ):
        await service.chat(service.session, position.id, "price this", {"sub": str(uuid.uuid4())}, None)
    return stored[-1]


@pytest.mark.asyncio
async def test_workspace_users_see_no_provider_detail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(workspace, "_current", SimpleNamespace(api_key="k"))
    content = await _turn(ValueError(SECRET_ERROR))
    assert "deepseek" not in content and "sk-ds" not in content
    assert content == workspace.PUBLIC_AI_ERROR


@pytest.mark.asyncio
async def test_an_unexpected_failure_is_never_echoed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(workspace, "_current", None)
    content = await _turn(RuntimeError(SECRET_ERROR))
    assert "deepseek" not in content and "sk-ds" not in content


@pytest.mark.asyncio
async def test_a_personal_install_keeps_the_actionable_message(monkeypatch: pytest.MonkeyPatch) -> None:
    # No Workspace AI: the caller configured the provider themselves, and
    # ai_client's ValueErrors are written for them.
    monkeypatch.setattr(workspace, "_current", None)
    assert await _turn(ValueError("AI API key is invalid or expired.")) == "AI API key is invalid or expired."
