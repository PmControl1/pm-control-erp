"""T17: Claude on Amazon Bedrock (EU) as the one language-model path (R9).

Bedrock is never called (R10). Request shapes are checked with botocore's
Stubber, which validates every ``converse`` call against the real Converse
API model and answers locally without opening a connection. Slow, rejecting
and failing calls use small fake clients.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import os
import threading
import uuid
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import boto3
import httpx
import pytest
import pytest_asyncio
from botocore.exceptions import ClientError, NoCredentialsError, ParamValidationError
from botocore.stub import ANY, Stubber
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

import app.core.outbound as outbound
from app.core.outbound import ModelCallsDisabledError
from app.modules.ai import ai_client, bedrock, workspace
from app.modules.ai.ai_client import call_ai, call_ai_tools, resolve_provider_and_key, resolve_provider_key_model

OPUS = "eu.anthropic.claude-opus-5-5"
SONNET = "eu.anthropic.claude-sonnet-5-5"
HAIKU = "eu.anthropic.claude-haiku-5-5"

# Server credentials the SDK's default chain picks up from the environment.
# None of them may ever appear in a response or a log line.
FAKE_KEY_ID = "AKIATESTSENTINEL0001"
FAKE_SECRET = "pmTestSecretKeySentinel0123456789abcdefXY"
FAKE_TOKEN = "pmTestSessionTokenSentinel" * 4
ACCOUNT = "123456789012"

PNG = b"\x89PNG\r\n\x1a\n" + b"page-one"
JPEG = b"\xff\xd8\xff\xe0" + b"page-two"

FORM = {
    "type": "object",
    "properties": {
        "contragent": {"type": "string"},
        "amount": {"type": "number", "minimum": 0},
        "currency": {"type": "string", "enum": ["BGN", "EUR"]},
    },
    "required": ["contragent", "amount", "currency"],
    "additionalProperties": False,
}


@pytest.fixture(autouse=True)
def _bedrock_env(monkeypatch: pytest.MonkeyPatch, tmp_path):
    """Defaults only: no PM_BEDROCK_* from the shell or a developer's .env."""
    for name in list(os.environ):
        if name.startswith("PM_BEDROCK_"):
            monkeypatch.delenv(name)
    monkeypatch.setitem(bedrock.BedrockSettings.model_config, "env_file", None)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", FAKE_KEY_ID)
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", FAKE_SECRET)
    monkeypatch.setenv("AWS_SESSION_TOKEN", FAKE_TOKEN)
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "aws-config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "aws-credentials"))
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    workspace.set_current(None)
    bedrock.reset()
    yield
    bedrock.reset()
    workspace.set_current(None)


def _stubbed_client() -> tuple[Any, Stubber]:
    client = boto3.session.Session().client("bedrock-runtime", region_name="eu-central-1")
    stubber = Stubber(client)
    stubber.activate()
    return client, stubber


@pytest.fixture
def stub(monkeypatch: pytest.MonkeyPatch):
    """A real Bedrock Runtime client whose calls Stubber checks and answers."""
    client, stubber = _stubbed_client()
    monkeypatch.setattr(bedrock, "_new_client", lambda *args: client)
    yield stubber
    stubber.deactivate()


def reply(
    *blocks: dict[str, Any],
    stop: str = "end_turn",
    input_tokens: int = 12,
    output_tokens: int = 5,
    cache_read: int | None = None,
    latency: int = 42,
) -> dict[str, Any]:
    usage: dict[str, Any] = {
        "inputTokens": input_tokens,
        "outputTokens": output_tokens,
        "totalTokens": input_tokens + output_tokens + (cache_read or 0),
    }
    if cache_read is not None:
        usage["cacheReadInputTokens"] = cache_read
    return {
        "output": {"message": {"role": "assistant", "content": list(blocks)}},
        "stopReason": stop,
        "usage": usage,
        "metrics": {"latencyMs": latency},
    }


def _client_error(code: str, message: str, status: int) -> ClientError:
    return ClientError(
        {"Error": {"Code": code, "Message": message}, "ResponseMetadata": {"HTTPStatusCode": status}}, "Converse"
    )


class _Recording:
    """Records each converse call and answers with a fixed reply or error."""

    def __init__(self, answer: dict[str, Any] | Exception) -> None:
        self.answer = answer
        self.models: list[str] = []

    def converse(self, **request: Any) -> dict[str, Any]:
        self.models.append(request["modelId"])
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


# ── Text, page images and tool use are formed correctly ─────────────────────


async def test_text_call_is_a_valid_converse_request(stub: Stubber) -> None:
    stub.add_response(
        "converse",
        reply({"text": "Здравей"}),
        {
            "modelId": OPUS,
            "system": [{"text": "Отговаряй кратко."}],
            "messages": [{"role": "user", "content": [{"text": "Кажи здравей"}]}],
            "inferenceConfig": {"maxTokens": 200},
        },
    )
    text, tokens = await call_ai(
        provider="bedrock", api_key="", system="Отговаряй кратко.", prompt="Кажи здравей", max_tokens=200
    )
    assert (text, tokens) == ("Здравей", 17)
    stub.assert_no_pending_responses()


async def test_image_call_sends_the_page_as_bytes_before_the_text(stub: Stubber) -> None:
    stub.add_response(
        "converse",
        reply({"text": "Фактура"}),
        {
            "modelId": OPUS,
            "system": ANY,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"image": {"format": "png", "source": {"bytes": PNG}}},
                        {"text": "Какъв е документът?"},
                    ],
                }
            ],
            "inferenceConfig": ANY,
        },
    )
    text, _ = await call_ai(
        provider="bedrock",
        api_key="",
        system="Класифицирай.",
        prompt="Какъв е документът?",
        image_base64=base64.b64encode(PNG).decode(),
        image_media_type="image/png",
    )
    assert text == "Фактура"


async def test_several_page_images_go_in_page_order(stub: Stubber) -> None:
    stub.add_response(
        "converse",
        reply({"text": "Две страници"}),
        {
            "modelId": OPUS,
            "system": ANY,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"image": {"format": "png", "source": {"bytes": PNG}}},
                        {"image": {"format": "jpeg", "source": {"bytes": JPEG}}},
                        {"text": "Опиши страниците."},
                    ],
                }
            ],
            "inferenceConfig": {"maxTokens": 4096},
        },
    )
    result = await bedrock.pm_text(
        "pm.ask",
        "Ти си асистент.",
        "Опиши страниците.",
        images=[bedrock.Image(PNG, "image/png"), bedrock.Image(JPEG, "image/jpeg")],
    )
    assert result.text == "Две страници"


async def test_unsupported_image_type_is_refused_before_any_call(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _Recording(reply({"text": "never"}))
    monkeypatch.setattr(bedrock, "_new_client", lambda *args: fake)
    with pytest.raises(bedrock.BedrockRequestError, match="PNG, JPEG, GIF or WebP"):
        await bedrock.pm_text("pm.ask", "", "Опиши.", images=[bedrock.Image(b"II*\x00", "image/tiff")])
    assert fake.models == []


async def test_tool_calls_round_trip_through_the_openai_shapes(stub: Stubber) -> None:
    tools = [
        {
            "type": "function",
            "function": {
                "name": "get_budget",
                "description": "Budget of one project",
                "parameters": {
                    "type": "object",
                    "properties": {"project": {"type": "string"}},
                    "required": ["project"],
                },
            },
        }
    ]
    messages = [
        {"role": "user", "content": "Колко са бюджетите на А и Б?"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "get_budget", "arguments": '{"project": "А"}'},
                },
                {
                    "id": "call_2",
                    "type": "function",
                    "function": {"name": "get_budget", "arguments": '{"project": "Б"}'},
                },
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": '{"total": 100}'},
        {"role": "tool", "tool_call_id": "call_2", "content": '{"total": 200}'},
    ]
    stub.add_response(
        "converse",
        reply({"toolUse": {"toolUseId": "tu_3", "name": "get_budget", "input": {"project": "В"}}}, stop="tool_use"),
        {
            "modelId": OPUS,
            "system": [{"text": "Отговаряй по данните."}],
            "messages": [
                {"role": "user", "content": [{"text": "Колко са бюджетите на А и Б?"}]},
                {
                    "role": "assistant",
                    "content": [
                        {"toolUse": {"toolUseId": "call_1", "name": "get_budget", "input": {"project": "А"}}},
                        {"toolUse": {"toolUseId": "call_2", "name": "get_budget", "input": {"project": "Б"}}},
                    ],
                },
                {
                    "role": "user",
                    "content": [
                        {"toolResult": {"toolUseId": "call_1", "content": [{"text": '{"total": 100}'}]}},
                        {"toolResult": {"toolUseId": "call_2", "content": [{"text": '{"total": 200}'}]}},
                    ],
                },
            ],
            "inferenceConfig": {"maxTokens": 4096},
            "toolConfig": {
                "tools": [
                    {
                        "toolSpec": {
                            "name": "get_budget",
                            "description": "Budget of one project",
                            "inputSchema": {"json": tools[0]["function"]["parameters"]},
                        }
                    }
                ]
            },
        },
    )
    body, tokens = await call_ai_tools("bedrock", "", "Отговаряй по данните.", "", messages, tools)
    choice = body["choices"][0]
    assert choice["finish_reason"] == "tool_calls"
    assert choice["message"]["tool_calls"] == [
        {"id": "tu_3", "type": "function", "function": {"name": "get_budget", "arguments": '{"project": "\\u0412"}'}}
    ]
    assert body["usage"]["total_tokens"] == tokens == 17


async def test_native_tool_round_carries_the_tool_choice(stub: Stubber) -> None:
    spec = bedrock.tool_spec("find_documents", {"type": "object", "properties": {"q": {"type": "string"}}}, "Search")
    stub.add_response(
        "converse",
        reply({"toolUse": {"toolUseId": "tu_1", "name": "find_documents", "input": {"q": "договор"}}}, stop="tool_use"),
        {
            "modelId": OPUS,
            "system": ANY,
            "messages": ANY,
            "inferenceConfig": ANY,
            "toolConfig": {"tools": [spec], "toolChoice": {"any": {}}},
        },
    )
    result = await bedrock.pm_tools(
        "pm.ask", "Търси.", [bedrock.user_message("Намери договора.")], [spec], tool_choice={"any": {}}
    )
    assert [(u.name, u.input) for u in result.tool_uses] == [("find_documents", {"q": "договор"})]


async def test_the_request_check_catches_a_malformed_request() -> None:
    """Control: the Stubber-backed client refuses a shape the Converse API does not have."""
    client, stubber = _stubbed_client()
    stubber.add_response("converse", reply({"text": "never returned"}), None)
    with pytest.raises(ParamValidationError):
        client.converse(
            modelId=OPUS,
            messages=[{"role": "user", "content": [{"image": {"format": "png", "source": {"base64": "AAAA"}}}]}],
        )
    with pytest.raises(ParamValidationError):
        client.converse(modelId=OPUS, messages=[], toolConfig={"tools": [], "toolChoice": {"tool": {}}})
    stubber.deactivate()


# ── JSON-schema output through a forced tool ─────────────────────────────────


def _forced_form_request(model: str = OPUS, *, strict: bool = False) -> dict[str, Any]:
    spec: dict[str, Any] = {
        "name": "submit_form",
        "description": "Submit the completed form.",
        "inputSchema": {"json": FORM},
    }
    if strict:
        spec["strict"] = True
    return {
        "modelId": model,
        "system": [{"text": "Попълни формата от документа."}],
        "messages": [
            {"role": "user", "content": [{"image": {"format": "png", "source": {"bytes": PNG}}}, {"text": "Фактура"}]}
        ],
        "inferenceConfig": {"maxTokens": 4096},
        "toolConfig": {"tools": [{"toolSpec": spec}], "toolChoice": {"tool": {"name": "submit_form"}}},
    }


async def _fill(**kwargs: Any) -> bedrock.StructuredResult:
    return await bedrock.pm_structured(
        "pm.input", "Попълни формата от документа.", "Фактура", FORM, images=[bedrock.Image(PNG, "image/png")], **kwargs
    )


async def test_forced_tool_form_that_matches_its_schema_is_returned(stub: Stubber) -> None:
    form = {"contragent": "Строител ООД", "amount": 1250.5, "currency": "BGN"}
    stub.add_response(
        "converse",
        reply({"toolUse": {"toolUseId": "tu_1", "name": "submit_form", "input": form}}, stop="tool_use"),
        _forced_form_request(),
    )
    filled = await _fill()
    assert filled.data == form
    assert filled.result.model == OPUS


async def test_strict_tool_flag_is_sent_when_asked(stub: Stubber) -> None:
    form = {"contragent": "Строител ООД", "amount": 1, "currency": "EUR"}
    stub.add_response(
        "converse",
        reply({"toolUse": {"toolUseId": "tu_1", "name": "submit_form", "input": form}}, stop="tool_use"),
        _forced_form_request(strict=True),
    )
    assert (await _fill(strict=True)).data == form


async def test_forced_tool_form_that_fails_its_schema_is_rejected(stub: Stubber) -> None:
    bad = {"amount": "сто и двадесет", "currency": "USD", "note": "x"}
    stub.add_response(
        "converse",
        reply({"toolUse": {"toolUseId": "tu_1", "name": "submit_form", "input": bad}}, stop="tool_use"),
        _forced_form_request(),
    )
    with pytest.raises(bedrock.BedrockSchemaError) as caught:
        await _fill()
    message = str(caught.value)
    assert "'contragent' is a required property" in message
    assert "$.amount: fails type" in message and "$.currency: fails enum" in message
    assert "'note' was unexpected" in message
    # The values came out of a document; the error names the field, not the value.
    assert "сто и двадесет" not in message and "USD" not in message


async def test_a_reply_without_the_form_is_rejected(stub: Stubber) -> None:
    stub.add_response("converse", reply({"text": "Не мога да прочета документа."}), _forced_form_request())
    with pytest.raises(bedrock.BedrockSchemaError, match="did not return"):
        await _fill()


async def test_a_form_cut_off_at_the_token_limit_is_rejected(stub: Stubber) -> None:
    partial = {"contragent": "Строител ООД", "amount": 1, "currency": "BGN"}
    stub.add_response(
        "converse",
        reply({"toolUse": {"toolUseId": "tu_1", "name": "submit_form", "input": partial}}, stop="max_tokens"),
        _forced_form_request(),
    )
    with pytest.raises(bedrock.BedrockSchemaError, match="token limit"):
        await _fill()


async def test_an_invalid_schema_is_a_caller_error_before_any_call(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _Recording(reply({"text": "never"}))
    monkeypatch.setattr(bedrock, "_new_client", lambda *args: fake)
    with pytest.raises(ValueError, match="not valid JSON Schema"):
        await bedrock.pm_structured("pm.input", "", "Фактура", {"type": "object", "properties": {"a": {"type": 7}}})
    with pytest.raises(ValueError, match="JSON object"):
        await bedrock.pm_structured("pm.input", "", "Фактура", {"type": "array"})
    assert fake.models == []


async def test_a_refusal_stops_the_step_and_still_logs_usage(stub: Stubber, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.modules.ai.bedrock")
    stub.add_response("converse", reply(stop="content_filtered", output_tokens=0), None)
    with pytest.raises(bedrock.BedrockRefusal):
        await bedrock.pm_text("pm.ask", "", "Въпрос", document_id="doc-1")
    assert "job=pm.ask document=doc-1" in caplog.text


# ── A workspace configured for Bedrock works with no API key ─────────────────


async def test_workspace_on_bedrock_resolves_and_calls_without_a_key(stub: Stubber) -> None:
    ws = workspace.WorkspaceAI(
        provider="bedrock", api_key="", model="", system_prompt="Пиши на български.", memory_enabled=False
    )
    workspace.set_current(ws)
    assert ws.ready and ws.require_key() == ""
    provider, key, model = resolve_provider_key_model(None)
    assert (provider, key, model) == ("bedrock", "", None)

    stub.add_response(
        "converse",
        reply({"text": "{}"}),
        {
            "modelId": OPUS,
            "system": [{"text": workspace.with_workspace_instructions("Return JSON.")}],
            "messages": [{"role": "user", "content": [{"text": "Извлечи данните."}]}],
            "inferenceConfig": {"maxTokens": 4096},
        },
    )
    text, _ = await call_ai(provider, key, "Return JSON.", "Извлечи данните.", model=model)
    assert text == "{}"


def test_a_keyed_provider_still_needs_its_key() -> None:
    """Control: the exemption is for Bedrock, not for a workspace that lost its key."""
    ws = workspace.WorkspaceAI(provider="deepseek", api_key="", model="", system_prompt="", memory_enabled=True)
    assert not ws.ready
    with pytest.raises(ValueError, match="could not be read"):
        ws.require_key()


def test_a_user_cannot_pick_bedrock_in_personal_settings(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """Server credentials are reachable only through the owner's workspace configuration."""
    for _provider, names in ai_client._ENV_KEY_NAMES:
        for name in names:
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    personal = SimpleNamespace(preferred_model="bedrock", metadata_={})
    with pytest.raises(ValueError, match="No AI API key configured"):
        resolve_provider_and_key(personal)


# ── A Bedrock call does not block the event loop ─────────────────────────────


class _Slow:
    """A converse call that blocks its thread until released, like a long model answer."""

    def __init__(self, hold: float, ticks: list[int]) -> None:
        self.hold = hold
        self.ticks = ticks
        self.entered = threading.Event()
        self.release = threading.Event()
        self.ticks_during_call = -1

    def converse(self, **request: Any) -> dict[str, Any]:
        start = self.ticks[0]
        self.entered.set()
        self.release.wait(self.hold)
        self.ticks_during_call = self.ticks[0] - start
        return reply({"text": "готово"})


def _app() -> FastAPI:
    app = FastAPI()

    @app.get("/summary")
    async def summary() -> dict[str, str]:
        text, _ = await call_ai(provider="bedrock", api_key="", system="", prompt="Обобщи документа.")
        return {"text": text}

    @app.get("/ping")
    async def ping() -> dict[str, bool]:
        return {"ok": True}

    return app


async def _heartbeat(ticks: list[int]) -> None:
    while True:
        await asyncio.sleep(0.005)
        ticks[0] += 1


async def test_a_bedrock_call_does_not_block_the_event_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    ticks = [0]
    fake = _Slow(hold=10.0, ticks=ticks)
    monkeypatch.setattr(bedrock, "_new_client", lambda *args: fake)
    beat = asyncio.create_task(_heartbeat(ticks))
    try:
        async with AsyncClient(transport=ASGITransport(app=_app()), base_url="http://test") as http:
            slow = asyncio.create_task(http.get("/summary"))
            for _ in range(1000):
                if fake.entered.is_set():
                    break
                await asyncio.sleep(0.005)
            assert fake.entered.is_set(), "the Bedrock call never started"

            ping = await asyncio.wait_for(http.get("/ping"), timeout=5)
            assert ping.json() == {"ok": True}
            assert not slow.done(), "the concurrent request must finish while the Bedrock call is in flight"

            fake.release.set()
            answered = await asyncio.wait_for(slow, timeout=5)
        assert answered.json() == {"text": "готово"}
        assert fake.ticks_during_call > 0
    finally:
        fake.release.set()
        beat.cancel()


async def test_the_event_loop_check_catches_a_blocking_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """Control: run the SDK call on the loop itself and the loop stops while it runs."""

    async def on_the_loop(func: Any, /, *args: Any, **kwargs: Any) -> Any:
        return func(*args, **kwargs)

    ticks = [0]
    fake = _Slow(hold=0.3, ticks=ticks)
    monkeypatch.setattr(bedrock, "_new_client", lambda *args: fake)
    monkeypatch.setattr(bedrock.asyncio, "to_thread", on_the_loop)
    beat = asyncio.create_task(_heartbeat(ticks))
    try:
        await asyncio.sleep(0.02)
        text, _ = await call_ai(provider="bedrock", api_key="", system="", prompt="Обобщи документа.")
    finally:
        beat.cancel()
    assert text == "готово"
    assert fake.ticks_during_call == 0


# ── A model rejection stops without fallback ─────────────────────────────────


@pytest.mark.parametrize(
    ("code", "message", "status", "expected"),
    [
        ("ValidationException", "The provided model identifier is invalid.", 400, bedrock.BedrockModelRejected),
        (
            "ValidationException",
            "Invocation of model ID anthropic.claude-opus-5-5 with on-demand throughput isn't supported.",
            400,
            bedrock.BedrockModelRejected,
        ),
        ("ResourceNotFoundException", "Model is not found.", 404, bedrock.BedrockModelRejected),
        (
            "AccessDeniedException",
            "You don't have access to the model with the specified model ID.",
            403,
            bedrock.BedrockAccessDenied,
        ),
    ],
)
async def test_a_rejected_model_stops_the_pm_step_after_one_call(
    monkeypatch: pytest.MonkeyPatch, code: str, message: str, status: int, expected: type
) -> None:
    fake = _Recording(_client_error(code, message, status))
    monkeypatch.setattr(bedrock, "_new_client", lambda *args: fake)
    with pytest.raises(expected) as caught:
        await bedrock.pm_structured("pm.sort", "Сортирай.", "Документ", FORM)
    assert isinstance(caught.value, bedrock.BedrockModelRejected)
    assert fake.models == [OPUS]
    if expected is bedrock.BedrockModelRejected:
        assert "no other model is tried" in str(caught.value)

    with pytest.raises(expected):
        await call_ai(provider="bedrock", api_key="", system="", prompt="Документ", job="pm.sort")
    assert fake.models == [OPUS, OPUS]


async def test_the_workspace_model_is_not_replaced_after_a_rejection(monkeypatch: pytest.MonkeyPatch) -> None:
    """Outside PM jobs too: Bedrock never self-heals onto another model (R9)."""
    fake = _Recording(_client_error("ValidationException", "The provided model identifier is invalid.", 400))
    monkeypatch.setattr(bedrock, "_new_client", lambda *args: fake)
    with pytest.raises(bedrock.BedrockModelRejected):
        await call_ai(provider="bedrock", api_key="", system="", prompt="Здравей", model="sonnet")
    assert fake.models == [SONNET]


async def test_a_bad_request_is_not_reported_as_a_rejected_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """Control: the model-rejection mapping is specific."""
    fake = _Recording(_client_error("ValidationException", "Input is too long for requested model.", 400))
    monkeypatch.setattr(bedrock, "_new_client", lambda *args: fake)
    with pytest.raises(bedrock.BedrockRequestError) as caught:
        await bedrock.pm_text("pm.ask", "", "Въпрос")
    assert not isinstance(caught.value, bedrock.BedrockModelRejected)


async def test_pm_jobs_never_go_to_another_provider() -> None:
    with pytest.raises(ValueError, match="Amazon Bedrock only"):
        await call_ai(provider="deepseek", api_key="sk-x", system="", prompt="Документ", job="pm.input")
    with pytest.raises(ValueError, match="Amazon Bedrock only"):
        await call_ai_tools("openrouter", "sk-x", "", "", [{"role": "user", "content": "?"}], [], job="pm.ask")


def _model_not_found() -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://provider.test/v1/chat/completions")
    response = httpx.Response(404, json={"error": {"message": "model not found"}}, request=request)
    return httpx.HTTPStatusError("404", request=request, response=response)


@pytest.mark.parametrize(("recover", "expected_models"), [(False, ["stale-model"]), (True, None)])
async def test_model_recovery_is_off_when_asked(recover: bool, expected_models: list[str] | None) -> None:
    """Disabled recovery makes one call; enabled recovery (the control) tries the fallbacks."""
    tried: list[str | None] = []

    def make_call(model_id: str | None):
        async def _call() -> tuple[str, int]:
            tried.append(model_id)
            raise _model_not_found()

        return _call

    with pytest.raises(ValueError) as caught:
        await ai_client._call_with_model_recovery("openrouter", make_call, "stale-model", recover=recover)
    if expected_models is not None:
        assert tried == expected_models
        assert "does not fall back" in str(caught.value)
    else:
        assert tried[0] == "stale-model" and len(tried) > 1


def test_recovery_is_never_allowed_for_bedrock_or_pm_jobs() -> None:
    assert not ai_client.model_recovery_allowed("bedrock", None)
    assert not ai_client.model_recovery_allowed("openrouter", "pm.ask")
    assert ai_client.model_recovery_allowed("openrouter", None)


# ── The staging switch (T01): MODEL_CALLS_ENABLED=false sends nothing ───────


def _model_calls(monkeypatch: pytest.MonkeyPatch, enabled: bool) -> None:
    """Set MODEL_CALLS_ENABLED for ``app.core.outbound``, as T01's own tests do."""
    stub = SimpleNamespace(model_calls_enabled=enabled, connector_sync_enabled=True)
    monkeypatch.setattr(outbound, "get_settings", lambda: stub)


async def _every_bedrock_path() -> None:
    await call_ai(provider="bedrock", api_key="", system="", prompt="Документ")
    await call_ai_tools("bedrock", "", "", "", [{"role": "user", "content": "?"}], [])
    await bedrock.pm_text("pm.ask", "", "Въпрос")
    await bedrock.pm_structured("pm.input", "", "Фактура", FORM)
    await bedrock.pm_tools(
        "pm.ask", "", [bedrock.user_message("Намери.")], [bedrock.tool_spec("t", {"type": "object"})]
    )


async def test_a_server_with_model_calls_off_sends_nothing_to_bedrock(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _Recording(reply({"text": "never"}))
    monkeypatch.setattr(bedrock, "_new_client", lambda *args: fake)
    _model_calls(monkeypatch, enabled=False)
    calls = [
        call_ai(provider="bedrock", api_key="", system="", prompt="Документ"),
        call_ai_tools("bedrock", "", "", "", [{"role": "user", "content": "?"}], []),
        bedrock.pm_text("pm.ask", "", "Въпрос"),
        bedrock.pm_structured("pm.input", "", "Фактура", FORM),
        bedrock.pm_tools("pm.ask", "", [bedrock.user_message("Намери.")], [bedrock.tool_spec("t", {"type": "object"})]),
    ]
    for call in calls:
        with pytest.raises(ModelCallsDisabledError, match="MODEL_CALLS_ENABLED=false"):
            await call
    assert fake.models == []


async def test_the_same_calls_reach_bedrock_when_model_calls_are_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Control: with the switch on, every path above does reach the (faked) client."""
    form = {"contragent": "Строител ООД", "amount": 1, "currency": "BGN"}
    answers = iter(
        [
            reply({"text": "ok"}),
            reply({"text": "ok"}),
            reply({"text": "ok"}),
            reply({"toolUse": {"toolUseId": "t1", "name": "submit_form", "input": form}}, stop="tool_use"),
            reply({"text": "ok"}),
        ]
    )

    class _Answering:
        models: list[str] = []

        def converse(self, **request: Any) -> dict[str, Any]:
            self.models.append(request["modelId"])
            return next(answers)

    fake = _Answering()
    monkeypatch.setattr(bedrock, "_new_client", lambda *args: fake)
    _model_calls(monkeypatch, enabled=True)
    await _every_bedrock_path()
    assert fake.models == [OPUS] * 5


# ── Per-job models: Opus 5.5 by default, overridable per job ─────────────────


def test_every_pm_job_defaults_to_opus() -> None:
    assert bedrock.job_models() == {"pm.sort": OPUS, "pm.input": OPUS, "pm.ask": OPUS}
    assert ai_client.default_model_for("bedrock") == OPUS


async def test_a_job_override_changes_only_that_job(monkeypatch: pytest.MonkeyPatch, stub: Stubber) -> None:
    monkeypatch.setenv("PM_BEDROCK_JOB_ASK", "sonnet")
    monkeypatch.setenv("PM_BEDROCK_JOB_INPUT", HAIKU)
    bedrock.reset()
    assert bedrock.job_models() == {"pm.sort": OPUS, "pm.input": HAIKU, "pm.ask": SONNET}

    for model in (SONNET, OPUS, HAIKU):
        stub.add_response(
            "converse", reply({"text": "ok"}), {"modelId": model, "messages": ANY, "inferenceConfig": ANY}
        )
    await bedrock.pm_text("pm.ask", "", "Въпрос")
    await call_ai(provider="bedrock", api_key="", system="", prompt="Документ", job="pm.sort")
    await call_ai(provider="bedrock", api_key="", system="", prompt="Документ", job="pm.input")
    stub.assert_no_pending_responses()


async def test_a_corrected_profile_id_follows_its_alias(monkeypatch: pytest.MonkeyPatch, stub: Stubber) -> None:
    monkeypatch.setenv("PM_BEDROCK_MODEL_OPUS", "eu.anthropic.claude-opus-5-5-v1:0")
    bedrock.reset()
    assert bedrock.job_model("pm.sort") == "eu.anthropic.claude-opus-5-5-v1:0"
    stub.add_response(
        "converse",
        reply({"text": "ok"}),
        {"modelId": "eu.anthropic.claude-opus-5-5-v1:0", "messages": ANY, "inferenceConfig": ANY},
    )
    await bedrock.pm_text("pm.sort", "", "Документ")


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("PM_BEDROCK_JOB_SORT", "global.anthropic.claude-opus-5-5"),
        ("PM_BEDROCK_JOB_SORT", "us.anthropic.claude-opus-5-5"),
        ("PM_BEDROCK_JOB_SORT", "gpt-4.1"),
        ("PM_BEDROCK_MODEL_OPUS", "anthropic.claude-opus-5-5"),
        ("PM_BEDROCK_REGION", "us-east-1"),
    ],
)
async def test_a_setting_outside_claude_in_the_eu_stops_before_any_call(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str
) -> None:
    """Control: an override cannot leave Claude through an EU profile (R9)."""
    fake = _Recording(reply({"text": "never"}))
    monkeypatch.setattr(bedrock, "_new_client", lambda *args: fake)
    monkeypatch.setenv(variable, value)
    bedrock.reset()
    with pytest.raises(bedrock.BedrockConfigError):
        await bedrock.pm_text("pm.sort", "", "Документ")
    assert fake.models == []


def test_an_unknown_pm_job_is_refused() -> None:
    with pytest.raises(ValueError, match="Unknown PM job"):
        bedrock.job_model("pm.other")


# ── Tokens and cost per job and per document ─────────────────────────────────


async def test_usage_is_logged_and_tallied_per_job_and_document(
    stub: Stubber, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="app.modules.ai.bedrock")
    first, second = uuid.uuid4(), uuid.uuid4()
    form = {"contragent": "Строител ООД", "amount": 10, "currency": "BGN"}
    stub.add_response(
        "converse",
        reply(
            {"toolUse": {"toolUseId": "t1", "name": "submit_form", "input": form}},
            stop="tool_use",
            input_tokens=1000,
            output_tokens=200,
            cache_read=500,
        ),
        None,
    )
    stub.add_response("converse", reply({"text": "ok"}, input_tokens=2000, output_tokens=100), None)
    with bedrock.track_usage() as tally:
        await _fill(document_id=first)
        await bedrock.pm_text("pm.sort", "", "Документ", document_id=second)

    # Opus in the EU: $4.40 in, $22 out, $0.22 cache read per million tokens.
    first_cost = Decimal("0.004400") + Decimal("0.004400") + Decimal("0.000110")
    second_cost = Decimal("0.008800") + Decimal("0.002200")
    assert [c.cost_usd for c in tally.calls] == [first_cost, second_cost]
    assert tally.cost_usd == first_cost + second_cost and tally.cost_complete
    assert tally.input_tokens == 3000 and tally.output_tokens == 300 and tally.total_tokens == 3800
    assert set(tally.by_document()) == {str(first), str(second)}
    assert f"job=pm.input document={first} model={OPUS} input_tokens=1000 output_tokens=200" in caplog.text
    assert f"cost_usd={first_cost:.6f}" in caplog.text
    assert f"job=pm.sort document={second}" in caplog.text


def test_long_prompts_use_the_long_context_rate() -> None:
    short = bedrock.estimate_cost(HAIKU, input_tokens=100_000, output_tokens=1000)
    long = bedrock.estimate_cost(HAIKU, input_tokens=100_001, output_tokens=1000)
    assert short == Decimal("0.011550")
    assert long == Decimal("0.057751")


async def test_a_model_without_a_price_is_logged_as_unknown_cost(
    monkeypatch: pytest.MonkeyPatch, stub: Stubber, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="app.modules.ai.bedrock")
    stub.add_response("converse", reply({"text": "ok"}), None)
    with bedrock.track_usage() as tally:
        await bedrock.pm_text("pm.ask", "", "Въпрос", model="eu.anthropic.claude-opus-5")
    assert tally.calls[0].cost_usd is None and not tally.cost_complete
    assert "cost_usd=unknown" in caplog.text


# ── No credential appears in responses or logs ───────────────────────────────


def test_redaction_masks_aws_identifiers() -> None:
    raw = f"User arn:aws:sts::{ACCOUNT}:assumed-role/pm/i-1 key {FAKE_KEY_ID} secret {FAKE_SECRET}"
    masked = bedrock.redact(raw)
    for secret in (ACCOUNT, FAKE_KEY_ID, FAKE_SECRET):
        assert secret in raw and secret not in masked
    assert "arn:aws:sts::[account]:assumed-role/pm/i-1" in masked
    assert bedrock.redact(f"model {OPUS} in eu-central-1") == f"model {OPUS} in eu-central-1"


async def test_no_credential_reaches_a_response_or_a_log(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    real_new_client = bedrock._new_client
    stubbers: list[Stubber] = []
    leaky = f"User: arn:aws:sts::{ACCOUNT}:assumed-role/pm-server/i-0 (key {FAKE_KEY_ID}) is not authorized"

    def server_client(*args: Any) -> Any:
        client = real_new_client(*args)  # the server's default credential chain
        stubber = Stubber(client)
        stubber.add_response("converse", reply({"text": "Готово"}), None)
        stubber.add_client_error("converse", "AccessDeniedException", leaky, 403)
        stubber.add_client_error("converse", "UnrecognizedClientException", "The security token is invalid.", 403)
        stubber.activate()
        stubbers.append(stubber)
        return client

    monkeypatch.setattr(bedrock, "_new_client", server_client)
    seen: list[str] = []
    text, _ = await call_ai(provider="bedrock", api_key="", system="", prompt="Здравей")
    seen.append(text)
    with pytest.raises(bedrock.BedrockAccessDenied) as denied:
        await call_ai(provider="bedrock", api_key="", system="", prompt="Здравей")
    seen.append(str(denied.value))
    with pytest.raises(bedrock.BedrockConfigError) as rejected:
        await call_ai(provider="bedrock", api_key="", system="", prompt="Здравей")
    seen.append(str(rejected.value))

    class _NoCredentials:
        def converse(self, **request: Any) -> dict[str, Any]:
            raise NoCredentialsError()

    bedrock.reset()
    monkeypatch.setattr(bedrock, "_new_client", lambda *args: _NoCredentials())
    with pytest.raises(bedrock.BedrockConfigError, match="no usable AWS credentials") as missing:
        await call_ai(provider="bedrock", api_key="", system="", prompt="Здравей")
    seen.append(str(missing.value))

    assert len(stubbers) == 1, "the real client factory ran on the server's credential chain"
    assert "[account]" in seen[1] and "[key id]" in seen[1]
    for secret in (FAKE_KEY_ID, FAKE_SECRET, FAKE_TOKEN, ACCOUNT):
        assert secret in leaky or secret in os.environ.values()  # the inputs did carry them
        assert all(secret not in s for s in seen), secret
        assert secret not in caplog.text, secret


# ── Owner settings over HTTP ─────────────────────────────────────────────────


@pytest_asyncio.fixture(scope="module")
async def client():
    from app.config import get_settings

    get_settings.cache_clear()
    from app.main import create_app

    app = create_app()
    async with app.router.lifespan_context(app):
        from app.database import Base, engine

        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            yield ac


async def _login(http: AsyncClient, role: str) -> dict[str, str]:
    from sqlalchemy import update

    from app.database import async_session_factory
    from app.modules.users.models import User

    tag = uuid.uuid4().hex[:8]
    email = f"bedrock-{role}-{tag}@test.io"
    password = f"BedrockAi{tag}9"
    reply_ = await http.post(
        "/api/v1/users/auth/register", json={"email": email, "password": password, "full_name": f"BR {tag}"}
    )
    assert reply_.status_code in (200, 201), reply_.text
    async with async_session_factory() as session:
        await session.execute(update(User).where(User.email == email).values(role=role, is_active=True))
        await session.commit()
    login = await http.post("/api/v1/users/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


async def test_owner_sets_up_bedrock_without_a_key(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, stub: Stubber
) -> None:
    owner = await _login(client, "admin")
    identity = await client.get("/api/v1/users/me/", headers=owner)
    assert identity.status_code == 200, identity.text
    monkeypatch.setenv("PLATFORM_OWNER_USER_IDS", identity.json()["id"])
    member = await _login(client, "editor")
    responses: list[httpx.Response] = []
    try:
        # Control: a provider that needs a key is still refused without one.
        refused = await client.put("/api/v1/ai/workspace/", headers=owner, json={"provider": "deepseek", "model": ""})
        assert refused.status_code == 422, refused.text

        saved = await client.put(
            "/api/v1/ai/workspace/",
            headers=owner,
            json={"provider": "bedrock", "model": "", "api_key": "typed-by-mistake-1234", "system_prompt": ""},
        )
        responses.append(saved)
        assert saved.status_code == 200, saved.text
        body = saved.json()
        assert body["provider"] == "bedrock" and body["model"] == OPUS
        assert body["key_set"] is False and body["key_hint"] is None
        assert "bedrock" in body["keyless_providers"] and "deepseek" not in body["keyless_providers"]
        assert body["bedrock"]["region"] == "eu-central-1"
        assert body["bedrock"]["jobs"] == {"pm.sort": OPUS, "pm.input": OPUS, "pm.ask": OPUS}

        from app.database import async_session_factory

        async with async_session_factory() as session:
            row = await workspace.load_row(session)
        assert row is not None and row.api_key is None, "no key is stored for Bedrock"
        assert resolve_provider_and_key(None) == ("bedrock", "")

        seen = await client.get("/api/v1/ai/workspace/", headers=member)
        assert seen.json() == {"configured": True, "memory_enabled": True, "can_manage": False}
        settings = await client.get("/api/v1/ai/settings/", headers=member)
        responses.extend([seen, settings])
        assert settings.json()["ai_ready"] is True

        stub.add_response(
            "converse",
            reply({"text": "OK"}),
            {
                "modelId": OPUS,
                "system": [{"text": "You are a connection test."}],
                "messages": [{"role": "user", "content": [{"text": "Reply with exactly: OK"}]}],
                "inferenceConfig": {"maxTokens": 10},
            },
        )
        tested = await client.post("/api/v1/ai/workspace/test/", headers=owner)
        responses.append(tested)
        assert tested.json()["success"], tested.text
        assert OPUS in tested.json()["message"]
        stub.assert_no_pending_responses()
    finally:
        removed = await client.delete("/api/v1/ai/workspace/", headers=owner)
        assert removed.status_code == 200 and not removed.json()["configured"]
    for response in responses:
        for secret in (FAKE_KEY_ID, FAKE_SECRET, FAKE_TOKEN, "typed-by-mistake-1234"):
            assert secret not in response.text
