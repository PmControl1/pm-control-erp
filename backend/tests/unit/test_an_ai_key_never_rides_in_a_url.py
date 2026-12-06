"""An AI provider key never travels in a URL, and a network failure never leaks one.

Gemini used to get its key as ``?key=...`` in the URL. httpx logs every
request URL at INFO and puts it in the text of an HTTP error, and a timeout
escaped the recovery wrapper as a raw httpx error, so the key could reach the
logs and, through unhandled errors, the response (AUD-008).
"""

from __future__ import annotations

import logging

import httpx
import pytest

from app.core.log_redaction import REDACTED, SecretQueryRedactionFilter, redact_secret_query
from app.modules.ai import ai_client

KEY = "AIzaSy-test-key-0000000000000000000"


def _mock_client(monkeypatch: pytest.MonkeyPatch, handler) -> None:  # type: ignore[no-untyped-def]
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        ai_client.httpx,
        "AsyncClient",
        lambda *a, **k: real_client(*a, **{**k, "transport": httpx.MockTransport(handler)}),
    )


@pytest.mark.asyncio
async def test_gemini_sends_its_key_in_a_header(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "ok"}]}}], "usageMetadata": {}})

    _mock_client(monkeypatch, handler)
    text, _ = await ai_client.call_gemini(KEY, "system", "prompt")

    assert text == "ok"
    assert KEY not in str(seen[0].url)
    assert seen[0].headers["x-goog-api-key"] == KEY


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [httpx.ReadTimeout("timed out"), httpx.ConnectError("refused")])
async def test_a_network_failure_becomes_a_plain_error(monkeypatch: pytest.MonkeyPatch, failure: Exception) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise failure

    _mock_client(monkeypatch, handler)
    with pytest.raises(ValueError) as caught:
        await ai_client._call_with_model_recovery(
            "gemini", lambda model: lambda: ai_client.call_gemini(KEY, "s", "p", model=model), None
        )
    assert KEY not in str(caught.value)
    assert "gemini" in str(caught.value)


def test_key_query_values_are_masked_in_log_lines() -> None:
    assert (
        redact_secret_query(f"https://x.example/v1?key={KEY}&alt=json")
        == f"https://x.example/v1?key={REDACTED}&alt=json"
    )
    assert KEY not in redact_secret_query(f"GET /maps?api_key={KEY}")


def test_httpx_request_lines_are_masked() -> None:
    record = logging.LogRecord(
        "httpx",
        logging.INFO,
        __file__,
        1,
        'HTTP Request: %s %s "%s %d %s"',
        ("POST", httpx.URL(f"https://g.example/m:generate?key={KEY}"), "HTTP/1.1", 200, "OK"),
        None,
    )
    SecretQueryRedactionFilter().filter(record)
    assert KEY not in record.getMessage()
