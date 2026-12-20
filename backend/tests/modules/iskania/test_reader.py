"""The direct Messages API adapter, against a mocked transport. Nothing leaves the machine."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.modules.iskania.anthropic_reader import (
    API_URL,
    API_VERSION,
    AnthropicReader,
    ImagePart,
    ReaderError,
    TextPart,
    reader_from_settings,
)
from app.modules.iskania.readings import READ_A_SCHEMA, READ_B_SCHEMA, ReadingA, check_page_coverage
from tests.modules.iskania.factories import page


def _answer(data: dict[str, Any], *, stop: str = "end_turn", model: str = "claude-opus-5-5") -> dict[str, Any]:
    return {
        "id": "msg_test",
        "type": "message",
        "model": model,
        "stop_reason": stop,
        "content": [{"type": "text", "text": json.dumps(data)}],
        "usage": {"input_tokens": 1200, "output_tokens": 300},
    }


def _reading_a(*ids: str) -> dict[str, Any]:
    return {"pages": [page(pid, "invoice", doc_number="0001").model_dump() for pid in ids]}


class Recorder:
    def __init__(self, responses: list[httpx.Response | Exception]) -> None:
        self.responses = responses
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        nxt = self.responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


async def _no_sleep(_: float) -> None:
    return None


def _reader(rec: Recorder, **kw: Any) -> AnthropicReader:
    return AnthropicReader(
        api_key="test-key", model="claude-opus-5-5", transport=httpx.MockTransport(rec), sleep=_no_sleep, **kw
    )


async def test_request_carries_ordered_labelled_images_and_the_schema() -> None:
    rec = Recorder([httpx.Response(200, json=_answer(_reading_a("f1p1", "f1p2")))])
    parts = [TextPart("intro"), ImagePart("Page f1p1", b"\xff\xd8one"), ImagePart("Page f1p2", b"\xff\xd8two")]
    answer, record = await _reader(rec).read(system="sys", parts=parts, schema=READ_A_SCHEMA, model_cls=ReadingA)
    assert [p.page_id for p in answer.pages] == ["f1p1", "f1p2"]
    req = rec.requests[0]
    assert str(req.url) == API_URL
    assert req.headers["x-api-key"] == "test-key"
    assert req.headers["anthropic-version"] == API_VERSION
    body = json.loads(req.content)
    assert body["model"] == "claude-opus-5-5"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["output_config"]["format"]["schema"] == READ_A_SCHEMA
    assert "temperature" not in body
    content = body["messages"][0]["content"]
    assert [c["type"] for c in content] == ["text", "text", "image", "text", "image"]
    assert content[1]["text"] == "Page f1p1" and content[3]["text"] == "Page f1p2"
    assert content[2]["source"]["media_type"] == "image/jpeg"
    assert record.input_tokens == 1200 and record.output_tokens == 300 and record.images == 2


async def test_transient_errors_are_retried_with_a_limit() -> None:
    rec = Recorder(
        [
            httpx.Response(529, json={"error": {"message": "overloaded"}}),
            httpx.ConnectError("boom"),
            httpx.Response(200, json=_answer(_reading_a("f1p1"))),
        ]
    )
    answer, record = await _reader(rec).read(
        system="s", parts=[ImagePart("Page f1p1", b"x")], schema=READ_A_SCHEMA, model_cls=ReadingA
    )
    assert record.attempts == 3
    assert len(answer.pages) == 1


async def test_retries_stop_and_say_so() -> None:
    rec = Recorder([httpx.Response(503) for _ in range(3)])
    with pytest.raises(ReaderError) as info:
        await _reader(rec).read(system="s", parts=[], schema=READ_A_SCHEMA, model_cls=ReadingA)
    assert info.value.retryable is True
    assert len(rec.requests) == 3


@pytest.mark.parametrize(
    ("status", "code"), [(401, "key_rejected"), (404, "model_not_found"), (413, "too_large"), (400, "api_error")]
)
async def test_permanent_errors_are_not_retried(status: int, code: str) -> None:
    rec = Recorder([httpx.Response(status, json={"error": {"message": "secret detail"}})])
    with pytest.raises(ReaderError) as info:
        await _reader(rec).read(system="s", parts=[], schema=READ_A_SCHEMA, model_cls=ReadingA)
    assert info.value.code == code
    assert "secret detail" not in info.value.safe_message
    assert len(rec.requests) == 1


async def test_truncation_is_retried_once_with_more_room_then_fails() -> None:
    rec = Recorder(
        [
            httpx.Response(200, json=_answer({}, stop="max_tokens")),
            httpx.Response(200, json=_answer({}, stop="max_tokens")),
        ]
    )
    with pytest.raises(ReaderError) as info:
        await _reader(rec).read(system="s", parts=[], schema=READ_A_SCHEMA, model_cls=ReadingA, max_tokens=1000)
    assert info.value.code == "truncated"
    assert [json.loads(r.content)["max_tokens"] for r in rec.requests] == [1000, 2000]


async def test_refusal_is_reported_not_parsed() -> None:
    rec = Recorder([httpx.Response(200, json=_answer({}, stop="refusal"))])
    with pytest.raises(ReaderError) as info:
        await _reader(rec).read(system="s", parts=[], schema=READ_A_SCHEMA, model_cls=ReadingA)
    assert info.value.code == "refusal"


async def test_an_answer_outside_the_schema_is_refused_on_our_side_too() -> None:
    rec = Recorder([httpx.Response(200, json=_answer({"pages": [{"page_id": "f1p1", "doc_type": "receipt"}]}))])
    with pytest.raises(ReaderError) as info:
        await _reader(rec).read(system="s", parts=[], schema=READ_A_SCHEMA, model_cls=ReadingA)
    assert info.value.code == "schema_invalid"


async def test_a_different_model_in_the_response_is_recorded_never_switched_to() -> None:
    rec = Recorder([httpx.Response(200, json=_answer(_reading_a("f1p1"), model="claude-opus-5-5-20260601"))])
    reader = _reader(rec)
    _, record = await reader.read(system="s", parts=[], schema=READ_A_SCHEMA, model_cls=ReadingA)
    assert record.model == "claude-opus-5-5-20260601"
    assert json.loads(rec.requests[0].content)["model"] == "claude-opus-5-5"


def test_page_coverage_requires_every_page_exactly_once() -> None:
    answer = ReadingA.model_validate(_reading_a("f1p1", "f1p1"))
    with pytest.raises(ValueError, match="duplicated"):
        check_page_coverage(answer, ["f1p1", "f1p2"])
    check_page_coverage(ReadingA.model_validate(_reading_a("f1p1", "f1p2")), ["f1p1", "f1p2"])


def _walk(schema: Any) -> list[dict[str, Any]]:
    out = []
    if isinstance(schema, dict):
        out.append(schema)
        for value in schema.values():
            out += _walk(value)
    elif isinstance(schema, list):
        for value in schema:
            out += _walk(value)
    return out


@pytest.mark.parametrize("schema", [READ_A_SCHEMA, READ_B_SCHEMA])
def test_schemas_stay_inside_what_structured_output_accepts(schema: dict[str, Any]) -> None:
    for node in _walk(schema):
        if node.get("type") == "object":
            assert node.get("additionalProperties") is False
            assert sorted(node["required"]) == sorted(node["properties"])
        assert not {"minimum", "maximum", "minLength", "maxLength", "oneOf", "not"} & set(node)
        assert not isinstance(node.get("type"), list), "union types are rationed by the API"
        assert "anyOf" not in node


def test_the_reader_uses_only_the_module_key() -> None:
    from types import SimpleNamespace

    from pydantic import SecretStr

    settings = SimpleNamespace(
        iskania_anthropic_api_key=None, anthropic_api_key="global-key", iskania_model="m", iskania_request_timeout_s=10
    )
    assert reader_from_settings(settings) is None
    settings.iskania_anthropic_api_key = SecretStr("module-key")
    reader = reader_from_settings(settings)
    assert reader is not None and reader.api_key == "module-key"
