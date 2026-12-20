"""The direct Messages API call this module makes, and nothing else.

Why a dedicated adapter instead of ``ai_client.call_anthropic``: that function
sends one optional image and returns text, and resolves the short model alias
through the platform's alias table (where ``claude-opus`` still means an older
model). Reading a payment packet needs ordered, labelled image blocks, a JSON
Schema the response is constrained to, and checks on why the response stopped.
It also has to use one key that belongs to this module and the exact model id
the operator configured, and never fall back to another model or provider.

The transport conventions are the platform's: httpx, an ``x-api-key`` header,
JSON in and out, a bounded timeout. The API version is the current one
(2026-10-21), so no sampling parameters are sent; nothing here needs them.

Nothing in this file logs page images, prompts, response bodies or anything
read from a document. Logs carry the attempt, the status, the duration and the
token counts, which is what an operator needs to see that it works and what it
costs.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import random
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

logger = logging.getLogger(__name__)

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2026-10-21"

#: Statuses worth another attempt: rate limit, transient server errors, overload.
RETRYABLE_STATUSES = frozenset({408, 409, 429, 500, 502, 503, 504, 529})
#: The largest response a reading may ask for after a truncated first attempt.
MAX_TOKENS_CEILING = 32000

T = TypeVar("T", bound=BaseModel)


class ReaderError(Exception):
    """A reading that did not produce a validated answer.

    ``code`` is stable and goes to the engineer's screen through a translation
    key; ``safe_message`` is English for logs and contains nothing from the
    documents or from the provider's response body.
    """

    def __init__(self, code: str, safe_message: str, *, retryable: bool = False) -> None:
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message
        self.retryable = retryable


@dataclass(frozen=True)
class TextPart:
    text: str


@dataclass(frozen=True)
class ImagePart:
    """One image, always preceded in the request by its own label."""

    label: str
    jpeg: bytes


Part = TextPart | ImagePart


@dataclass
class CallRecord:
    """What one successful reading cost and which model answered it."""

    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    attempts: int = 1
    duration_ms: int = 0
    request_id: str | None = None
    images: int = 0

    def to_json(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "attempts": self.attempts,
            "duration_ms": self.duration_ms,
            "request_id": self.request_id,
            "images": self.images,
        }


@dataclass
class AnthropicReader:
    """Calls the Messages API with structured output and validates the answer."""

    api_key: str
    model: str
    timeout: float = 240.0
    max_attempts: int = 3
    transport: httpx.AsyncBaseTransport | None = None
    sleep: Callable[[float], Awaitable[None]] = field(default=asyncio.sleep)

    async def read(
        self,
        *,
        system: str,
        parts: Sequence[Part],
        schema: dict[str, Any],
        model_cls: type[T],
        max_tokens: int = 8000,
    ) -> tuple[T, CallRecord]:
        """Send the parts in order and return the validated answer.

        Raises:
            ReaderError: with ``retryable`` set when the batch may be tried
                again later (the API stayed unavailable through every attempt).
        """
        if not self.api_key:
            raise ReaderError("not_configured", "No API key is configured for payment requests")
        if not self.model:
            raise ReaderError("not_configured", "No model is configured for payment requests")

        content = _content_blocks(parts)
        images = sum(1 for p in parts if isinstance(p, ImagePart))
        tokens = max_tokens
        truncation_retry_used = False
        attempt = 0
        started = time.monotonic()
        while True:
            attempt += 1
            payload = {
                "model": self.model,
                "max_tokens": tokens,
                "system": system,
                "messages": [{"role": "user", "content": content}],
                "output_config": {"format": {"type": "json_schema", "schema": schema}},
            }
            try:
                data, request_id = await self._post(payload)
            except ReaderError as exc:
                if exc.retryable and attempt < self.max_attempts:
                    await self.sleep(_backoff(attempt, getattr(exc, "retry_after", None)))
                    continue
                raise

            stop = data.get("stop_reason")
            usage = data.get("usage") or {}
            logger.info(
                "iskania read: attempt=%d stop=%s images=%d in=%s out=%s",
                attempt,
                stop,
                images,
                usage.get("input_tokens"),
                usage.get("output_tokens"),
            )
            if stop == "max_tokens":
                if not truncation_retry_used and tokens < MAX_TOKENS_CEILING:
                    truncation_retry_used = True
                    tokens = min(tokens * 2, MAX_TOKENS_CEILING)
                    continue
                raise ReaderError("truncated", "The answer was cut off at the token limit")
            if stop == "refusal":
                raise ReaderError("refusal", "The model declined to read these pages")
            if stop != "end_turn":
                raise ReaderError("unexpected_stop", f"Unexpected stop reason {stop!r}")

            text = "".join(
                block.get("text", "")
                for block in data.get("content") or []
                if isinstance(block, dict) and block.get("type") == "text"
            )
            try:
                raw = json.loads(text)
            except (TypeError, ValueError) as exc:
                raise ReaderError("invalid_json", "The answer was not valid JSON") from exc
            try:
                answer = model_cls.model_validate(raw)
            except ValidationError as exc:
                # Field names only; values could be document content.
                fields = sorted({".".join(str(p) for p in err["loc"]) for err in exc.errors()})[:10]
                raise ReaderError("schema_invalid", f"The answer failed validation at {fields}") from exc

            record = CallRecord(
                model=str(data.get("model") or self.model),
                input_tokens=int(usage.get("input_tokens") or 0),
                output_tokens=int(usage.get("output_tokens") or 0),
                attempts=attempt,
                duration_ms=int((time.monotonic() - started) * 1000),
                request_id=request_id,
                images=images,
            )
            if record.model != self.model:
                # Recorded and logged, never acted on: we asked for one model
                # and did not switch. A dated snapshot name is the usual cause.
                logger.warning("iskania read: requested model %s, response names %s", self.model, record.model)
            return answer, record

    async def _post(self, payload: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": API_VERSION,
            "content-type": "application/json",
        }
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=self.timeout) as client:
                response = await client.post(API_URL, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise ReaderError("timeout", "The API did not answer in time", retryable=True) from exc
        except httpx.TransportError as exc:
            raise ReaderError("network", "The API could not be reached", retryable=True) from exc

        request_id = response.headers.get("request-id")
        status = response.status_code
        if status in RETRYABLE_STATUSES:
            err = ReaderError(
                "overloaded" if status == 529 else "rate_limited" if status == 429 else "api_unavailable",
                f"The API answered HTTP {status}",
                retryable=True,
            )
            err.retry_after = _retry_after(response)  # type: ignore[attr-defined]
            raise err
        if status == 401 or status == 403:
            raise ReaderError("key_rejected", f"The API rejected the key (HTTP {status})")
        if status == 404:
            raise ReaderError("model_not_found", "The configured model was not found (HTTP 404)")
        if status == 413:
            raise ReaderError("too_large", "The pages were too large for one request (HTTP 413)")
        if status >= 400:
            raise ReaderError("api_error", f"The API refused the request (HTTP {status})")
        try:
            return response.json(), request_id
        except ValueError as exc:
            raise ReaderError("invalid_response", "The API response was not JSON", retryable=True) from exc


def _content_blocks(parts: Sequence[Part]) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for part in parts:
        if isinstance(part, TextPart):
            blocks.append({"type": "text", "text": part.text})
        else:
            blocks.append({"type": "text", "text": part.label})
            blocks.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/jpeg",
                        "data": base64.b64encode(part.jpeg).decode("ascii"),
                    },
                }
            )
    return blocks


def _retry_after(response: httpx.Response) -> float | None:
    raw = response.headers.get("retry-after")
    try:
        return float(raw) if raw is not None else None
    except ValueError:
        return None


def _backoff(attempt: int, retry_after: float | None) -> float:
    if retry_after is not None:
        return min(max(retry_after, 0.5), 30.0)
    return min(2.0**attempt + random.uniform(0, 1), 30.0)  # noqa: S311 - jitter, not security


def reader_from_settings(settings: Any) -> AnthropicReader | None:
    """The configured reader, or None when no key is set.

    Reads only this module's own key; the platform-wide provider keys are
    deliberately not consulted.
    """
    secret = getattr(settings, "iskania_anthropic_api_key", None)
    key = secret.get_secret_value() if secret is not None else ""
    if not key:
        return None
    return AnthropicReader(
        api_key=key,
        model=str(getattr(settings, "iskania_model", "") or ""),
        timeout=float(getattr(settings, "iskania_request_timeout_s", 240.0)),
    )
