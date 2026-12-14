"""A staging copy can switch off model calls and connector sync (T01).

``deploy/pmpm/docker-compose.staging.yml`` sets MODEL_CALLS_ENABLED=false and
CONNECTOR_SYNC_ENABLED=false, because staging runs on a copy of the office's
database: the provider keys users saved and the connector sources admins
registered come with it. These tests pin that a switched-off deployment builds
no request at all - every client below is faked, so a request that got as far
as the client is recorded rather than sent - and, as the positive control, that
the same call still reaches the (faked) provider when the switch is on.
"""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import HTTPException

import app.core.outbound as outbound
import app.modules.ai.ai_client as ai_client
import app.modules.connectors.router as connectors_router
import app.modules.connectors.service as connectors_service
import app.modules.erp_chat.service as chat_service
import app.modules.phonelog.transcription as transcription
from app.config import Settings
from app.core.outbound import (
    CONNECTOR_SYNC_OFF_MESSAGE,
    MODEL_CALLS_OFF_MESSAGE,
    ConnectorSyncDisabledError,
    ModelCallsDisabledError,
)

SWITCH_VARS = (
    "MODEL_CALLS_ENABLED",
    "OE_MODEL_CALLS_ENABLED",
    "CONNECTOR_SYNC_ENABLED",
    "OE_CONNECTOR_SYNC_ENABLED",
)


@pytest.fixture
def switches(monkeypatch: pytest.MonkeyPatch):
    """Set the two switches for ``app.core.outbound`` without touching the settings cache."""

    def _set(*, model_calls: bool = True, connector_sync: bool = True) -> None:
        stub = SimpleNamespace(model_calls_enabled=model_calls, connector_sync_enabled=connector_sync)
        monkeypatch.setattr(outbound, "get_settings", lambda: stub)

    return _set


def _fake_clients(monkeypatch: pytest.MonkeyPatch, module: Any, answer: dict[str, Any]) -> list[httpx.Request]:
    """Replace ``module.httpx.AsyncClient`` with one whose transport records and answers."""
    sent: list[httpx.Request] = []

    def _answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json=answer)

    real_client = httpx.AsyncClient

    def _client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = httpx.MockTransport(_answer)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(module.httpx, "AsyncClient", _client)
    return sent


ANTHROPIC_ANSWER = {"content": [{"type": "text", "text": "ok"}], "usage": {"input_tokens": 3, "output_tokens": 2}}
OPENAI_ANSWER = {
    "choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
}
GEMINI_ANSWER = {
    "candidates": [{"content": {"parts": [{"text": "ok"}]}}],
    "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 2},
}


# ── The settings ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("field", ["model_calls_enabled", "connector_sync_enabled"])
def test_both_switches_are_on_unless_a_deployment_turns_them_off(field: str, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in SWITCH_VARS:
        monkeypatch.delenv(name, raising=False)
    assert getattr(Settings(_env_file=None), field) is True


@pytest.mark.parametrize(
    ("env_name", "field"),
    [
        ("MODEL_CALLS_ENABLED", "model_calls_enabled"),
        ("OE_MODEL_CALLS_ENABLED", "model_calls_enabled"),
        ("CONNECTOR_SYNC_ENABLED", "connector_sync_enabled"),
        ("OE_CONNECTOR_SYNC_ENABLED", "connector_sync_enabled"),
    ],
)
def test_each_switch_reads_its_documented_variable(env_name: str, field: str, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in SWITCH_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(env_name, "false")
    assert getattr(Settings(_env_file=None), field) is False
    monkeypatch.setenv(env_name, "true")
    assert getattr(Settings(_env_file=None), field) is True


def test_the_checks_follow_the_live_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """End to end through ``get_settings``, not a stub: the variable the override sets is the one read."""
    from app.config import get_settings

    for name in SWITCH_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MODEL_CALLS_ENABLED", "false")
    monkeypatch.setenv("CONNECTOR_SYNC_ENABLED", "false")
    get_settings.cache_clear()
    try:
        with pytest.raises(ModelCallsDisabledError):
            outbound.ensure_model_calls_enabled()
        with pytest.raises(ConnectorSyncDisabledError):
            outbound.ensure_connector_sync_enabled()
        monkeypatch.setenv("MODEL_CALLS_ENABLED", "true")
        monkeypatch.setenv("CONNECTOR_SYNC_ENABLED", "true")
        get_settings.cache_clear()
        outbound.ensure_model_calls_enabled()
        outbound.ensure_connector_sync_enabled()
    finally:
        get_settings.cache_clear()


def test_a_refused_model_call_is_the_value_error_the_ai_features_already_handle() -> None:
    error = ModelCallsDisabledError()
    assert isinstance(error, ValueError)
    assert str(error) == MODEL_CALLS_OFF_MESSAGE
    assert "MODEL_CALLS_ENABLED" in str(error)
    assert "CONNECTOR_SYNC_ENABLED" in str(ConnectorSyncDisabledError())


# ── The shared AI client: every transport ─────────────────────────────────

TRANSPORTS = [
    pytest.param(lambda: ai_client.call_anthropic("sk-ant-test", "system", "prompt"), ANTHROPIC_ANSWER, id="anthropic"),
    pytest.param(lambda: ai_client.call_openai("sk-test", "system", "prompt"), OPENAI_ANSWER, id="openai"),
    pytest.param(lambda: ai_client.call_gemini("g-test", "system", "prompt"), GEMINI_ANSWER, id="gemini"),
    pytest.param(
        lambda: ai_client.call_openai_compatible("openrouter", "or-test", "system", "prompt"),
        OPENAI_ANSWER,
        id="openai-compatible",
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("call", "answer"), TRANSPORTS)
async def test_a_switched_off_server_sends_no_model_request(
    call: Any, answer: dict[str, Any], switches: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    switches(model_calls=False)
    sent = _fake_clients(monkeypatch, ai_client, answer)
    with pytest.raises(ModelCallsDisabledError):
        await call()
    assert sent == []


@pytest.mark.asyncio
@pytest.mark.parametrize(("call", "answer"), TRANSPORTS)
async def test_the_same_call_reaches_the_provider_when_model_calls_are_on(
    call: Any, answer: dict[str, Any], switches: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    switches(model_calls=True)
    sent = _fake_clients(monkeypatch, ai_client, answer)
    text, _tokens = await call()
    assert text == "ok"
    assert len(sent) == 1


@pytest.mark.asyncio
async def test_the_dispatcher_hands_the_refusal_to_its_callers_unchanged(
    switches: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``call_ai`` maps provider errors; a refusal must pass through it, not be retried on a fallback model."""
    switches(model_calls=False)
    sent = _fake_clients(monkeypatch, ai_client, ANTHROPIC_ANSWER)
    with pytest.raises(ModelCallsDisabledError):
        await ai_client.call_ai("anthropic", "sk-ant-test", "system", "prompt")
    with pytest.raises(ModelCallsDisabledError):
        await ai_client.call_ai_tools("openrouter", "or-test", "system", "system", [], [])
    assert sent == []


# ── The assistant chat's own provider calls ───────────────────────────────

CHAT_CALLS = [
    pytest.param("_call_anthropic", ANTHROPIC_ANSWER, id="anthropic"),
    pytest.param("_call_openai", OPENAI_ANSWER, id="openai"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("method", "answer"), CHAT_CALLS)
async def test_the_chat_sends_nothing_when_model_calls_are_off(
    method: str, answer: dict[str, Any], switches: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    switches(model_calls=False)
    sent = _fake_clients(monkeypatch, chat_service, answer)
    service = chat_service.ERPChatService(session=object())  # type: ignore[arg-type]
    with pytest.raises(ModelCallsDisabledError):
        await getattr(service, method)("key-test", [{"role": "user", "content": "hi"}], None)
    assert sent == []


@pytest.mark.asyncio
@pytest.mark.parametrize(("method", "answer"), CHAT_CALLS)
async def test_the_chat_reaches_the_provider_when_model_calls_are_on(
    method: str, answer: dict[str, Any], switches: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    switches(model_calls=True)
    sent = _fake_clients(monkeypatch, chat_service, answer)
    service = chat_service.ERPChatService(session=object())  # type: ignore[arg-type]
    await getattr(service, method)("key-test", [{"role": "user", "content": "hi"}], None)
    assert len(sent) == 1
    assert json.loads(sent[0].content)["messages"]


# ── Speech to text ────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_no_recording_is_uploaded_when_model_calls_are_off(
    switches: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    switches(model_calls=False)
    sent = _fake_clients(monkeypatch, transcription, {"text": "Добър ден", "duration": 2.0})
    result = await transcription.transcribe_audio(b"RIFF....WAVE", "call.wav", api_key="sk-test")
    assert result.available is False
    assert result.error == "model calls are switched off on this server"
    assert sent == []


@pytest.mark.asyncio
async def test_a_recording_is_transcribed_when_model_calls_are_on(
    switches: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    switches(model_calls=True)
    sent = _fake_clients(monkeypatch, transcription, {"text": "Добър ден", "duration": 2.0, "language": "bg"})
    result = await transcription.transcribe_audio(b"RIFF....WAVE", "call.wav", api_key="sk-test")
    assert result.available is True
    assert result.text == "Добър ден"
    assert len(sent) == 1


# ── Connector sync ────────────────────────────────────────────────────────


def _source() -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), project_id=uuid.uuid4(), name="Site drop", root_path="/nowhere")


class _StopAtTheFolder(Exception):
    """Raised by the fake folder scan: the sync got as far as reading the source."""


@pytest.fixture
def scans(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []

    def _scan(root_path: str) -> list[dict]:
        seen.append(root_path)
        raise _StopAtTheFolder

    monkeypatch.setattr(connectors_service, "scan_watched_folder", _scan)
    return seen


@pytest.mark.asyncio
async def test_a_switched_off_sync_never_reads_the_source(switches: Any, scans: list[str]) -> None:
    switches(connector_sync=False)
    service = connectors_service.ConnectorService(session=object())  # type: ignore[arg-type]
    with pytest.raises(ConnectorSyncDisabledError):
        await service.sync_source(_source())  # type: ignore[arg-type]
    assert scans == []


@pytest.mark.asyncio
async def test_a_sync_reads_the_source_when_switched_on(switches: Any, scans: list[str]) -> None:
    switches(connector_sync=True)
    service = connectors_service.ConnectorService(session=object())  # type: ignore[arg-type]
    with pytest.raises(_StopAtTheFolder):
        await service.sync_source(_source())  # type: ignore[arg-type]
    assert scans == ["/nowhere"]


@pytest.fixture
def sync_route(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The sync route with its service and access check faked; returns the order things ran in."""
    calls: list[str] = []
    source = _source()

    class _Service:
        def __init__(self, session: object) -> None:
            pass

        async def get_source(self, source_id: uuid.UUID) -> SimpleNamespace:
            return source

        async def sync_source(self, src: SimpleNamespace, *, user_id: str | None = None) -> dict:
            calls.append("sync")
            outbound.ensure_connector_sync_enabled()
            return {
                "source_id": str(src.id),
                "created": 0,
                "duplicate": 0,
                "already_known": 0,
                "total": 0,
                "created_document_ids": [],
                "failed": [],
            }

    async def _access(project_id: uuid.UUID, user_id: str, session: object) -> None:
        calls.append("access")

    monkeypatch.setattr(connectors_router, "ConnectorService", _Service)
    monkeypatch.setattr(connectors_router, "verify_project_access", _access)
    return calls


@pytest.mark.asyncio
async def test_the_sync_route_answers_503_after_checking_access(switches: Any, sync_route: list[str]) -> None:
    switches(connector_sync=False)
    with pytest.raises(HTTPException) as caught:
        await connectors_router.sync_source(uuid.uuid4(), "user-1", object())  # type: ignore[arg-type]
    assert caught.value.status_code == 503
    assert caught.value.detail == {"code": "connector_sync_disabled", "message": CONNECTOR_SYNC_OFF_MESSAGE}
    assert sync_route == ["access", "sync"]


@pytest.mark.asyncio
async def test_the_sync_route_answers_normally_when_switched_on(switches: Any, sync_route: list[str]) -> None:
    switches(connector_sync=True)
    result = await connectors_router.sync_source(uuid.uuid4(), "user-1", object())  # type: ignore[arg-type]
    assert result.total == 0
    assert sync_route == ["access", "sync"]
