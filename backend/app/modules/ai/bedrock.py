"""Claude on Amazon Bedrock in the EU: the one language-model path for PM jobs (R9).

What lives here:

* the settings: the region, the EU inference profile behind each model alias
  (``opus``, ``sonnet``, ``haiku``), the model each PM job runs on, and the
  prices used to log cost. All of them are environment settings with the
  ``PM_BEDROCK_`` prefix, read from the same ``.env`` files as the app's own;
* the Converse API call, run in a worker thread because the AWS SDK blocks;
* request building for text, page images and tool use, and the reverse for
  responses, including JSON output through a forced tool, validated against
  its schema before anyone sees it;
* error mapping. A rejected model, missing credentials, a refusal or a form
  that fails its schema becomes a :class:`BedrockError` that stops the step.
  Nothing here retries with another model or another provider;
* usage: every call logs its tokens and estimated cost with its job and
  document, and adds them to any :func:`track_usage` tally that is open;
* the deployment's model-call switch (``MODEL_CALLS_ENABLED``, T01): when a
  server such as staging turns it off, no Bedrock request is built.

Credentials come only from the server, through the AWS SDK's default chain:
environment variables, the shared config files, or the instance or task role.
No user and no database row ever holds one, and nothing in this module reads
one, so none can reach a response or a log line from here.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import functools
import json
import logging
import re
import time
import uuid
from collections.abc import Iterator, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.config import _find_env_file
from app.core.outbound import ensure_model_calls_enabled

logger = logging.getLogger(__name__)

#: The provider id, as stored in the workspace configuration.
PROVIDER = "bedrock"

#: The jobs whose model is a setting of its own (evaluation.md 8.2).
PM_JOBS: tuple[str, ...] = ("pm.sort", "pm.input", "pm.ask")

#: Short names an owner can use instead of a profile ID, in any model setting.
MODEL_ALIASES: tuple[str, ...] = ("opus", "sonnet", "haiku")

#: Every job starts on Opus; a job moves only when a smaller model meets the
#: same targets on the private set (R9, evaluation.md 8.2).
DEFAULT_ALIAS = "opus"

_JOB_SETTING: dict[str, str] = {"pm.sort": "job_sort", "pm.input": "job_input", "pm.ask": "job_ask"}


def is_pm_job(job: str | None) -> bool:
    """Whether *job* is one of the PM jobs, which never fall back (R9)."""
    return job is not None and job.startswith("pm.")


# ── Settings ─────────────────────────────────────────────────────────────────


class Rates(BaseModel):
    """USD per million tokens."""

    input: Decimal
    output: Decimal
    cache_read: Decimal = Decimal(0)
    cache_write: Decimal = Decimal(0)


class PriceCard(Rates):
    """A model's rates, with the higher tier some models charge for long prompts.

    The tier is chosen from all the input tokens of one request (fresh, cache
    read and cache write together) and applies to the whole request.
    """

    long_context_threshold: int | None = None
    long_context: Rates | None = None


def _default_prices() -> dict[str, PriceCard]:
    """List prices for the EU profiles: the global price plus the 10% regional premium.

    Keyed by alias, so a corrected profile ID keeps its price. Recorded for
    cost reporting only; they never decide which model runs (R15).
    """
    return {
        "opus": PriceCard(
            input=Decimal("4.40"), output=Decimal("22.00"), cache_read=Decimal("0.22"), cache_write=Decimal("5.50")
        ),
        "sonnet": PriceCard(
            input=Decimal("2.20"), output=Decimal("11.00"), cache_read=Decimal("0.11"), cache_write=Decimal("2.75")
        ),
        "haiku": PriceCard(
            input=Decimal("0.11"),
            output=Decimal("0.55"),
            cache_read=Decimal("0.011"),
            cache_write=Decimal("0.1375"),
            long_context_threshold=100_000,
            long_context=Rates(
                input=Decimal("0.55"),
                output=Decimal("2.75"),
                cache_read=Decimal("0.055"),
                cache_write=Decimal("0.6875"),
            ),
        ),
    }


class BedrockSettings(BaseSettings):
    """Set once by the owner in the server environment (``PM_BEDROCK_*``).

    ``model_*`` name the EU inference profile behind each alias. ``job_*`` name
    the model of each PM job: an alias or a full EU profile ID. ``prices`` is
    JSON keyed by alias or by model ID, in USD per million tokens.
    """

    model_config = SettingsConfigDict(
        env_prefix="PM_BEDROCK_",
        env_file=_find_env_file() or None,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    region: str = "eu-central-1"
    model_opus: str = "eu.anthropic.claude-opus-5-5"
    model_sonnet: str = "eu.anthropic.claude-sonnet-5-5"
    model_haiku: str = "eu.anthropic.claude-haiku-5-5"
    job_sort: str = DEFAULT_ALIAS
    job_input: str = DEFAULT_ALIAS
    job_ask: str = DEFAULT_ALIAS
    #: Attempts per call, including the first, for throttling and transient
    #: errors. Always the same model: the SDK's own retry, never a fallback.
    max_attempts: int = Field(default=3, ge=1, le=10)
    connect_timeout: float = Field(default=10.0, gt=0, le=120)
    prices: dict[str, PriceCard] = Field(default_factory=_default_prices)


@functools.lru_cache(maxsize=1)
def settings() -> BedrockSettings:
    """The Bedrock settings of this process."""
    return BedrockSettings()


def reset() -> None:
    """Forget the cached settings and clients (tests, or after changing the environment)."""
    settings.cache_clear()
    _cached_client.cache_clear()
    _warn_unpriced.cache_clear()


# ── Errors ───────────────────────────────────────────────────────────────────


class BedrockError(ValueError):
    """A Bedrock step failed and stops. Nothing retries it on another model or provider.

    A ``ValueError``, so callers that already turn provider errors into a
    message for the user keep doing so.
    """


class BedrockConfigError(BedrockError):
    """The server is not set up for Bedrock: settings, credentials or the SDK."""


class BedrockModelRejected(BedrockError):
    """Bedrock refused the model ID: unknown, not offered in the region, or not enabled."""


class BedrockAccessDenied(BedrockModelRejected):
    """The server's AWS identity may not invoke this model."""


class BedrockRequestError(BedrockError):
    """Bedrock rejected the request itself (too large, a bad image, too many tokens)."""


class BedrockThrottled(BedrockError):
    """Bedrock is limiting this account's requests."""


class BedrockTimeout(BedrockError):
    """Bedrock did not answer in time."""


class BedrockUnavailable(BedrockError):
    """Bedrock or the network failed."""


class BedrockRefusal(BedrockError):
    """The model or a guardrail declined to answer."""


class BedrockSchemaError(BedrockError):
    """The forced-tool form was missing, cut off, or does not match its schema."""


# Access key IDs, account numbers inside ARNs, and anything shaped like a
# secret key or session token. Applied to every AWS message before it is
# logged or raised. The SDK does not put secrets in its errors, but an
# account number or a key ID in an ARN would still reach a log.
_ACCESS_KEY_ID = re.compile(r"\b(?:AKIA|ASIA|AIDA|AROA|AIPA|ANPA|ANVA|APKA|AGPA)[A-Z0-9]{12,}\b")
_ARN_ACCOUNT = re.compile(r"(arn:aws[\w-]*:[\w-]+:[\w-]*:)\d{12}(?=:)")
_SECRET_LIKE = re.compile(r"(?<![A-Za-z0-9/+=])[A-Za-z0-9/+=]{40,}(?![A-Za-z0-9/+=])")


def redact(text: str) -> str:
    """*text* with AWS key IDs, account numbers and secret-shaped strings masked."""
    text = _ACCESS_KEY_ID.sub("[key id]", text)
    text = _ARN_ACCOUNT.sub(r"\1[account]", text)
    return _SECRET_LIKE.sub("[redacted]", text)


_CREDENTIAL_ERRORS = frozenset(
    {
        "NoCredentialsError",
        "PartialCredentialsError",
        "CredentialRetrievalError",
        "NoRegionError",
        "ProfileNotFound",
        "UnauthorizedSSOTokenError",
        "SSOTokenLoadError",
        "TokenRetrievalError",
    }
)
_CREDENTIAL_CODES = frozenset(
    {
        "UnrecognizedClientException",
        "InvalidSignatureException",
        "IncompleteSignature",
        "InvalidClientTokenId",
        "SignatureDoesNotMatch",
        "ExpiredTokenException",
        "ExpiredToken",
        "MissingAuthenticationToken",
    }
)
_MODEL_MESSAGE_HINTS = (
    "model identifier",
    "model id",
    "inference profile",
    "on-demand throughput",
    "end of its life",
    "end-of-life",
    "model is not",
    "isn't supported",
    "is not supported",
    "legacy",
)


def _map_error(exc: Exception, model: str, region: str) -> BedrockError:
    """Turn an SDK exception into the :class:`BedrockError` the caller sees."""
    name = type(exc).__name__
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        if name in _CREDENTIAL_ERRORS:
            return BedrockConfigError(
                "The server has no usable AWS credentials for Bedrock. Give the server an IAM role, or set its "
                "AWS environment credentials, with permission to invoke the model."
            )
        if "Timeout" in name:
            return BedrockTimeout(f"Bedrock did not answer in time ({model}). Please try again in a moment.")
        if name in ("EndpointConnectionError", "ConnectionClosedError", "ConnectionError", "ProxyConnectionError"):
            return BedrockUnavailable(f"Could not reach Bedrock in {region}. Please try again later.")
        return BedrockError(f"Bedrock call failed ({name}): {redact(str(exc))[:300]}")

    error = response.get("Error") or {}
    code = str(error.get("Code") or name)
    detail = redact(str(error.get("Message") or ""))[:300]
    low = detail.lower()
    if code in _CREDENTIAL_CODES:
        return BedrockConfigError(
            "AWS did not accept the server's credentials for Bedrock. Check the server's IAM role or AWS "
            "environment credentials."
        )
    if code == "AccessDeniedException":
        return BedrockAccessDenied(
            f'The server\'s AWS identity may not invoke "{model}" in {region}. Enable access to the model in the '
            f"Bedrock console and allow bedrock:InvokeModel on the inference profile. AWS said: {detail}"
        )
    if code == "ResourceNotFoundException" or (
        code == "ValidationException" and "model" in low and any(hint in low for hint in _MODEL_MESSAGE_HINTS)
    ):
        return BedrockModelRejected(
            f'Bedrock rejected the model "{model}" in {region}. The step stops here; no other model is tried. '
            f"Check the inference profile ID in the Bedrock console and the PM_BEDROCK_* settings. AWS said: {detail}"
        )
    if code == "ValidationException":
        return BedrockRequestError(f"Bedrock rejected the request ({model}): {detail}")
    if code in ("ThrottlingException", "ServiceQuotaExceededException", "ModelNotReadyException"):
        return BedrockThrottled(f"Bedrock is limiting requests for {model}. Please wait a moment and try again.")
    if code == "ModelTimeoutException":
        return BedrockTimeout(f"Bedrock did not answer in time ({model}). Please try again in a moment.")
    if code in ("ServiceUnavailableException", "InternalServerException", "ModelErrorException"):
        return BedrockUnavailable(f"Bedrock could not complete the request ({model}, {code}). Please try again later.")
    return BedrockError(f"Bedrock call failed ({model}, {code}): {detail}")


# ── Models ───────────────────────────────────────────────────────────────────

_EU_PROFILE = re.compile(r"^eu\.anthropic\.claude-[a-z0-9][a-z0-9.:\-]*$")
_EU_PROFILE_ARN = re.compile(r"^arn:aws:bedrock:eu-[a-z]+-\d+:\d{12}:(?:application-)?inference-profile/[\w.:\-]+$")


def require_eu_region(region: str) -> str:
    """*region* if it is an EU region, else :class:`BedrockConfigError` (R9)."""
    if not re.fullmatch(r"eu-[a-z]+-\d+", region or ""):
        raise BedrockConfigError(
            f'PM_BEDROCK_REGION is "{region}". Bedrock must run in an EU region, for example eu-central-1.'
        )
    return region


def require_eu_claude(model_id: str) -> str:
    """*model_id* if it is Claude through an EU inference profile, else :class:`BedrockConfigError` (R9)."""
    if _EU_PROFILE.match(model_id) or _EU_PROFILE_ARN.match(model_id):
        return model_id
    raise BedrockConfigError(
        f'The Bedrock model "{model_id}" is not Claude through an EU inference profile. Use an ID that starts '
        f'with "eu.anthropic.claude-", an EU inference-profile ARN, or one of: {", ".join(MODEL_ALIASES)}.'
    )


def resolve_model(choice: str | None) -> str:
    """The EU inference profile a model choice means.

    Blank means Opus. An alias (``opus``, ``sonnet``, ``haiku``, with or
    without a ``claude-`` prefix) means the profile its setting names.
    Anything else is taken as a profile ID or ARN. Every result is checked to
    be Claude through an EU profile.
    """
    raw = (choice or "").strip()
    alias = raw.lower().removeprefix("claude-") if raw else DEFAULT_ALIAS
    model_id = str(getattr(settings(), f"model_{alias}")).strip() if alias in MODEL_ALIASES else raw
    return require_eu_claude(model_id)


def job_model(job: str) -> str:
    """The model a PM job runs on: its own setting, Opus unless the owner changed it."""
    setting = _JOB_SETTING.get(job)
    if setting is None:
        raise ValueError(f"Unknown PM job {job!r}; expected one of {', '.join(PM_JOBS)}.")
    return resolve_model(str(getattr(settings(), setting)))


def job_models() -> dict[str, str]:
    """Every PM job with the model it runs on."""
    return {job: job_model(job) for job in PM_JOBS}


def default_model() -> str:
    """The Opus profile, as configured. Never raises: used for display."""
    return settings().model_opus.strip()


def describe() -> dict[str, Any]:
    """The region and models in effect, for the owner's settings screen. Never raises.

    Region and profile IDs only: credentials are not settings of this module
    and are never read here.
    """
    current = settings()
    jobs: dict[str, str] = {}
    for job in PM_JOBS:
        try:
            jobs[job] = job_model(job)
        except BedrockError as exc:
            jobs[job] = f"invalid: {exc}"
    return {
        "region": current.region,
        "models": {alias: str(getattr(current, f"model_{alias}")).strip() for alias in MODEL_ALIASES},
        "jobs": jobs,
    }


def alias_of(model_id: str) -> str | None:
    """The alias whose setting names *model_id*, if any."""
    current = settings()
    for alias in MODEL_ALIASES:
        if str(getattr(current, f"model_{alias}")).strip() == model_id:
            return alias
    return None


# ── Cost and usage ───────────────────────────────────────────────────────────

_MILLION = Decimal(1_000_000)


@functools.lru_cache(maxsize=64)
def _warn_unpriced(model_id: str) -> None:
    """Say once per model that its cost cannot be estimated."""
    logger.warning("Bedrock: no price set for %s; its cost is logged as unknown", model_id)


def estimate_cost(
    model_id: str,
    *,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> Decimal | None:
    """Estimated USD cost of one call, or None when the model has no price setting."""
    prices = settings().prices
    alias = alias_of(model_id)
    card = prices.get(model_id) or (prices.get(alias) if alias else None)
    if card is None:
        _warn_unpriced(model_id)
        return None
    rates: Rates = card
    prompt = input_tokens + cache_read_tokens + cache_write_tokens
    if (
        card.long_context is not None
        and card.long_context_threshold is not None
        and prompt > card.long_context_threshold
    ):
        rates = card.long_context
    total = (
        Decimal(input_tokens) * rates.input
        + Decimal(output_tokens) * rates.output
        + Decimal(cache_read_tokens) * rates.cache_read
        + Decimal(cache_write_tokens) * rates.cache_write
    ) / _MILLION
    return total.quantize(Decimal("0.000001"))


@dataclass(frozen=True)
class BedrockUsage:
    """What one call used, logged for its job and document."""

    model: str
    job: str | None
    document_id: str | None
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: Decimal | None
    latency_ms: int

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens + self.cache_read_tokens + self.cache_write_tokens


@dataclass
class UsageTally:
    """The calls made while a :func:`track_usage` block was open."""

    calls: list[BedrockUsage] = field(default_factory=list)

    @property
    def input_tokens(self) -> int:
        return sum(c.input_tokens for c in self.calls)

    @property
    def output_tokens(self) -> int:
        return sum(c.output_tokens for c in self.calls)

    @property
    def total_tokens(self) -> int:
        return sum(c.total_tokens for c in self.calls)

    @property
    def cost_usd(self) -> Decimal:
        """The sum of the known costs; see :attr:`cost_complete`."""
        return sum((c.cost_usd for c in self.calls if c.cost_usd is not None), Decimal(0))

    @property
    def cost_complete(self) -> bool:
        """False when a call's model had no price, so :attr:`cost_usd` is a lower bound."""
        return all(c.cost_usd is not None for c in self.calls)

    def by_document(self) -> dict[str | None, list[BedrockUsage]]:
        grouped: dict[str | None, list[BedrockUsage]] = {}
        for call in self.calls:
            grouped.setdefault(call.document_id, []).append(call)
        return grouped


_TALLIES: ContextVar[tuple[UsageTally, ...]] = ContextVar("pm_bedrock_usage_tallies", default=())


@contextlib.contextmanager
def track_usage() -> Iterator[UsageTally]:
    """Collect the usage of every Bedrock call made inside the block, in this task.

    A pipeline step wraps one document in it to store that document's tokens
    and cost. Blocks nest; each one sees the calls made inside it.
    """
    tally = UsageTally()
    token = _TALLIES.set((*_TALLIES.get(), tally))
    try:
        yield tally
    finally:
        _TALLIES.reset(token)


def _record(usage: BedrockUsage) -> None:
    cost = "unknown" if usage.cost_usd is None else f"{usage.cost_usd:.6f}"
    logger.info(
        "Bedrock usage: job=%s document=%s model=%s input_tokens=%d output_tokens=%d cache_read_tokens=%d "
        "cache_write_tokens=%d cost_usd=%s latency_ms=%d",
        usage.job or "-",
        usage.document_id or "-",
        usage.model,
        usage.input_tokens,
        usage.output_tokens,
        usage.cache_read_tokens,
        usage.cache_write_tokens,
        cost,
        usage.latency_ms,
        extra={
            "ai_provider": PROVIDER,
            "ai_job": usage.job,
            "ai_document_id": usage.document_id,
            "ai_model": usage.model,
            "ai_input_tokens": usage.input_tokens,
            "ai_output_tokens": usage.output_tokens,
            "ai_cache_read_tokens": usage.cache_read_tokens,
            "ai_cache_write_tokens": usage.cache_write_tokens,
            "ai_cost_usd": cost,
            "ai_latency_ms": usage.latency_ms,
        },
    )
    for tally in _TALLIES.get():
        tally.calls.append(usage)


# ── Requests ─────────────────────────────────────────────────────────────────

_IMAGE_FORMATS: dict[str, str] = {
    "image/png": "png",
    "image/jpeg": "jpeg",
    "image/jpg": "jpeg",
    "image/pjpeg": "jpeg",
    "image/gif": "gif",
    "image/webp": "webp",
}


@dataclass(frozen=True)
class Image:
    """One image, such as a rendered page, as raw bytes."""

    data: bytes
    media_type: str = "image/png"

    @classmethod
    def from_base64(cls, encoded: str, media_type: str = "image/jpeg") -> Image:
        try:
            data = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            raise BedrockRequestError("The image is not valid base64.") from None
        return cls(data=data, media_type=media_type)


def image_block(image: Image) -> dict[str, Any]:
    """A Converse image block. The SDK sends the bytes; they are never base64 here."""
    fmt = _IMAGE_FORMATS.get(image.media_type.split(";")[0].strip().lower())
    if fmt is None:
        raise BedrockRequestError(f"Bedrock cannot read {image.media_type!r} images; use PNG, JPEG, GIF or WebP.")
    if not image.data:
        raise BedrockRequestError("The image is empty.")
    return {"image": {"format": fmt, "source": {"bytes": image.data}}}


def user_message(prompt: str, images: Sequence[Image] = ()) -> dict[str, Any]:
    """A user turn: the images first, then the text, as Claude reads best."""
    content: list[dict[str, Any]] = [image_block(image) for image in images]
    if prompt and prompt.strip():
        content.append({"text": prompt})
    if not content:
        raise BedrockRequestError("Nothing to send: the prompt is empty.")
    return {"role": "user", "content": content}


def tool_spec(
    name: str, input_schema: Mapping[str, Any], description: str = "", *, strict: bool = False
) -> dict[str, Any]:
    """A Converse tool definition.

    ``strict`` asks Bedrock to constrain the tool input to the schema while it
    is generated. It accepts only a subset of JSON Schema, so it is off unless
    the caller turns it on for a schema that fits; the returned input is
    validated against the schema either way.
    """
    spec: dict[str, Any] = {"name": name, "inputSchema": {"json": dict(input_schema)}}
    if description:
        spec["description"] = description
    if strict:
        spec["strict"] = True
    return {"toolSpec": spec}


def force_tool(name: str) -> dict[str, Any]:
    """A ``toolChoice`` that makes the model call *name* and nothing else."""
    return {"tool": {"name": name}}


def build_request(
    *,
    model: str,
    system: str,
    messages: Sequence[Mapping[str, Any]],
    max_tokens: int,
    tools: Sequence[Mapping[str, Any]] | None = None,
    tool_choice: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The keyword arguments of one ``converse`` call."""
    request: dict[str, Any] = {
        "modelId": model,
        "messages": [dict(m) for m in messages],
        "inferenceConfig": {"maxTokens": int(max_tokens)},
    }
    if system and system.strip():
        request["system"] = [{"text": system}]
    if tools:
        tool_config: dict[str, Any] = {"tools": [dict(t) for t in tools]}
        if tool_choice is not None:
            tool_config["toolChoice"] = dict(tool_choice)
        request["toolConfig"] = tool_config
    elif tool_choice is not None:
        raise ValueError("A tool choice needs tools.")
    return request


# ── Responses ────────────────────────────────────────────────────────────────

#: Stop reasons that mean the model or a guardrail declined.
_REFUSAL_STOPS = frozenset({"content_filtered", "guardrail_intervened", "refusal"})


@dataclass(frozen=True)
class ToolUse:
    """One tool call the model made."""

    id: str
    name: str
    input: Any


@dataclass(frozen=True)
class BedrockResult:
    """One Converse answer."""

    model: str
    text: str
    tool_uses: tuple[ToolUse, ...]
    stop_reason: str
    content: tuple[dict[str, Any], ...]
    usage: BedrockUsage

    def require_text(self) -> str:
        """The answer's text, or :class:`BedrockError` when there is none."""
        if self.text.strip():
            return self.text
        if self.stop_reason == "max_tokens":
            raise BedrockError(f"The answer from {self.model} hit the token limit before any text. Raise max tokens.")
        raise BedrockError(f"{self.model} returned an empty answer (stop reason: {self.stop_reason}).")


@dataclass(frozen=True)
class StructuredResult:
    """A form filled through a forced tool and checked against its schema."""

    data: dict[str, Any]
    result: BedrockResult


def _int(value: Any) -> int:
    return int(value) if isinstance(value, int | float) and not isinstance(value, bool) else 0


def _parse(
    response: Mapping[str, Any], *, model: str, job: str | None, document_id: str | None, elapsed_ms: int
) -> BedrockResult:
    message = (response.get("output") or {}).get("message") or {}
    blocks = tuple(b for b in (message.get("content") or []) if isinstance(b, dict))
    text = "".join(b["text"] for b in blocks if isinstance(b.get("text"), str))
    uses = tuple(
        ToolUse(id=str(use.get("toolUseId") or ""), name=str(use.get("name") or ""), input=use.get("input"))
        for b in blocks
        if isinstance(use := b.get("toolUse"), dict)
    )
    raw_usage = response.get("usage") or {}
    input_tokens = _int(raw_usage.get("inputTokens"))
    output_tokens = _int(raw_usage.get("outputTokens"))
    cache_read = _int(raw_usage.get("cacheReadInputTokens"))
    cache_write = _int(raw_usage.get("cacheWriteInputTokens"))
    latency = _int((response.get("metrics") or {}).get("latencyMs")) or elapsed_ms
    usage = BedrockUsage(
        model=model,
        job=job,
        document_id=document_id,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read,
        cache_write_tokens=cache_write,
        cost_usd=estimate_cost(
            model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read,
            cache_write_tokens=cache_write,
        ),
        latency_ms=latency,
    )
    return BedrockResult(
        model=model,
        text=text,
        tool_uses=uses,
        stop_reason=str(response.get("stopReason") or ""),
        content=blocks,
        usage=usage,
    )


# ── Transport ────────────────────────────────────────────────────────────────


def _new_client(region: str, read_timeout: float, connect_timeout: float, max_attempts: int) -> Any:
    """A Bedrock Runtime client on the server's default AWS credential chain."""
    try:
        import boto3
        from botocore.config import Config
    except ImportError:
        raise BedrockConfigError(
            "The Bedrock provider needs the AWS SDK (boto3, in the [server] extra) installed on the server."
        ) from None
    return boto3.session.Session().client(
        "bedrock-runtime",
        region_name=region,
        config=Config(
            read_timeout=read_timeout,
            connect_timeout=connect_timeout,
            retries={"max_attempts": max_attempts, "mode": "standard"},
        ),
    )


@functools.lru_cache(maxsize=8)
def _cached_client(region: str, read_timeout: float, connect_timeout: float, max_attempts: int) -> Any:
    """One client per configuration, shared by every caller: clients are thread-safe.

    Keyed only by server settings, so nothing in it belongs to a user.
    """
    return _new_client(region, read_timeout, connect_timeout, max_attempts)


def _client(read_timeout: float) -> Any:
    current = settings()
    return _cached_client(
        require_eu_region(current.region), float(read_timeout), current.connect_timeout, current.max_attempts
    )


def _converse_blocking(request: dict[str, Any], read_timeout: float) -> Any:
    """The SDK call. Blocks, so it only ever runs in a worker thread."""
    return _client(read_timeout).converse(**request)


async def _send(request: dict[str, Any], timeout: float | None) -> tuple[Mapping[str, Any], int]:
    from app.modules.ai.ai_client import effective_ai_timeout

    region = settings().region
    started = time.monotonic()
    try:
        response = await asyncio.to_thread(_converse_blocking, request, effective_ai_timeout(timeout))
    except BedrockError:
        raise
    except Exception as exc:
        mapped = _map_error(exc, str(request.get("modelId", "")), region)
        logger.warning("Bedrock call failed: %s: %s", type(mapped).__name__, mapped)
        raise mapped from None
    if not isinstance(response, Mapping):
        raise BedrockError("Bedrock returned an unreadable response.")
    return response, int((time.monotonic() - started) * 1000)


async def converse(
    *,
    system: str,
    messages: Sequence[Mapping[str, Any]],
    model: str | None = None,
    max_tokens: int = 4096,
    tools: Sequence[Mapping[str, Any]] | None = None,
    tool_choice: Mapping[str, Any] | None = None,
    timeout: float | None = None,
    job: str | None = None,
    document_id: str | uuid.UUID | None = None,
) -> BedrockResult:
    """One Converse call, off the event loop. Usage is logged even when the answer is refused.

    Args:
        system: System prompt, sent as it is.
        messages: Converse messages, starting with a user turn.
        model: Alias, EU profile ID or ARN. Blank means Opus.
        max_tokens: Maximum output tokens.
        tools: Converse tool definitions (:func:`tool_spec`).
        tool_choice: ``{"auto": {}}``, ``{"any": {}}`` or :func:`force_tool`.
        timeout: Read timeout in seconds; defaults to the app's AI timeout.
        job: Job label for the usage log, such as ``pm.sort``.
        document_id: Document the call is about, for the usage log.

    Raises:
        ModelCallsDisabledError: When MODEL_CALLS_ENABLED is false (staging,
            T01): checked before anything is built, so nothing leaves the server.
        BedrockError: For every failure. None of them is retried on another model.
    """
    ensure_model_calls_enabled()
    model_id = resolve_model(model)
    request = build_request(
        model=model_id, system=system, messages=messages, max_tokens=max_tokens, tools=tools, tool_choice=tool_choice
    )
    response, elapsed_ms = await _send(request, timeout)
    result = _parse(
        response,
        model=model_id,
        job=job,
        document_id=str(document_id) if document_id is not None else None,
        elapsed_ms=elapsed_ms,
    )
    _record(result.usage)
    if result.stop_reason in _REFUSAL_STOPS:
        raise BedrockRefusal(f"{model_id} declined to answer (stop reason: {result.stop_reason}).")
    return result


# ── Structured output ────────────────────────────────────────────────────────


def schema_validator(schema: Mapping[str, Any]) -> Any:
    """A validator for *schema*, after checking the schema itself.

    Raises:
        ValueError: If the schema is not a valid JSON object schema (a caller bug).
        BedrockConfigError: If jsonschema is not installed.
    """
    try:
        import jsonschema
    except ImportError:
        raise BedrockConfigError(
            "Checking model output against its schema needs the jsonschema package (in the [server] extra)."
        ) from None
    if not isinstance(schema, Mapping) or schema.get("type") != "object":
        raise ValueError('A tool schema must describe a JSON object ("type": "object").')
    cls = jsonschema.validators.validator_for(schema, default=jsonschema.Draft202012Validator)
    try:
        cls.check_schema(schema)
    except jsonschema.SchemaError as exc:
        raise ValueError(f"The tool schema is not valid JSON Schema: {exc.message}") from None
    return cls(schema, format_checker=cls.FORMAT_CHECKER)


def _json_path(path: Sequence[Any]) -> str:
    return "$" + "".join(f"[{p}]" if isinstance(p, int) else f".{p}" for p in path)


def _problem(error: Any) -> str:
    """One schema violation, described without the offending value.

    The value came out of a document, and this text can reach logs and users.
    """
    where = _json_path(list(error.absolute_path))
    if error.validator in ("required", "additionalProperties", "propertyNames"):
        return f"{where}: {error.message}"
    if error.validator in ("type", "enum", "const", "format", "minimum", "maximum", "minLength", "maxLength"):
        return f"{where}: fails {error.validator}={json.dumps(error.validator_value, default=str)[:80]}"
    return f"{where}: fails {error.validator}"


def validate_form(validator: Any, data: Any, tool_name: str) -> dict[str, Any]:
    """*data* if it matches the schema, else :class:`BedrockSchemaError` naming what failed."""
    errors = sorted(validator.iter_errors(data), key=lambda e: [str(p) for p in e.absolute_path])
    if errors:
        problems = "; ".join(_problem(e) for e in errors[:5])
        more = f" (and {len(errors) - 5} more)" if len(errors) > 5 else ""
        raise BedrockSchemaError(f'The "{tool_name}" form from the model does not match its schema: {problems}{more}.')
    if not isinstance(data, dict):
        raise BedrockSchemaError(f'The "{tool_name}" form from the model is not a JSON object.')
    return data


async def structured(
    *,
    system: str,
    prompt: str,
    schema: Mapping[str, Any],
    tool_name: str = "submit_form",
    tool_description: str = "Submit the completed form.",
    images: Sequence[Image] = (),
    model: str | None = None,
    max_tokens: int = 4096,
    timeout: float | None = None,
    job: str | None = None,
    document_id: str | uuid.UUID | None = None,
    strict: bool = False,
) -> StructuredResult:
    """Fill a form: one tool whose input is *schema*, forced with ``toolChoice``.

    The tool input is validated against the schema before it is returned; a
    form that is missing, cut off at the token limit or invalid raises
    :class:`BedrockSchemaError` and is never returned in part.
    """
    validator = schema_validator(schema)
    result = await converse(
        system=system,
        messages=[user_message(prompt, images)],
        model=model,
        max_tokens=max_tokens,
        tools=[tool_spec(tool_name, schema, tool_description, strict=strict)],
        tool_choice=force_tool(tool_name),
        timeout=timeout,
        job=job,
        document_id=document_id,
    )
    use = next((u for u in result.tool_uses if u.name == tool_name), None)
    if result.stop_reason == "max_tokens":
        raise BedrockSchemaError(f'The "{tool_name}" form was cut off at the token limit. Raise max tokens.')
    if use is None:
        raise BedrockSchemaError(
            f'{result.model} did not return the "{tool_name}" form (stop reason: {result.stop_reason}).'
        )
    return StructuredResult(data=validate_form(validator, use.input, tool_name), result=result)


# ── PM jobs ──────────────────────────────────────────────────────────────────
#
# The PM pipeline and Ask call these. They run on Bedrock whatever provider the
# workspace chat uses, on the job's own model, and pass the system prompt as
# given: the caller decides whether the owner's instructions belong in it.


def _require_pm_job(job: str) -> None:
    if job not in _JOB_SETTING:
        raise ValueError(f"Unknown PM job {job!r}; expected one of {', '.join(PM_JOBS)}.")


async def pm_text(
    job: str,
    system: str,
    prompt: str,
    *,
    images: Sequence[Image] = (),
    model: str | None = None,
    max_tokens: int = 4096,
    timeout: float | None = None,
    document_id: str | uuid.UUID | None = None,
) -> BedrockResult:
    """A text answer for a PM job. ``model`` overrides the job's setting (evaluation runs)."""
    _require_pm_job(job)
    result = await converse(
        system=system,
        messages=[user_message(prompt, images)],
        model=model or job_model(job),
        max_tokens=max_tokens,
        timeout=timeout,
        job=job,
        document_id=document_id,
    )
    result.require_text()
    return result


async def pm_structured(
    job: str,
    system: str,
    prompt: str,
    schema: Mapping[str, Any],
    *,
    tool_name: str = "submit_form",
    tool_description: str = "Submit the completed form.",
    images: Sequence[Image] = (),
    model: str | None = None,
    max_tokens: int = 4096,
    timeout: float | None = None,
    document_id: str | uuid.UUID | None = None,
    strict: bool = False,
) -> StructuredResult:
    """A schema-checked form for a PM job (the sorter and input steps)."""
    _require_pm_job(job)
    return await structured(
        system=system,
        prompt=prompt,
        schema=schema,
        tool_name=tool_name,
        tool_description=tool_description,
        images=images,
        model=model or job_model(job),
        max_tokens=max_tokens,
        timeout=timeout,
        job=job,
        document_id=document_id,
        strict=strict,
    )


async def pm_tools(
    job: str,
    system: str,
    messages: Sequence[Mapping[str, Any]],
    tools: Sequence[Mapping[str, Any]],
    *,
    tool_choice: Mapping[str, Any] | None = None,
    model: str | None = None,
    max_tokens: int = 4096,
    timeout: float | None = None,
    document_id: str | uuid.UUID | None = None,
) -> BedrockResult:
    """One round of a tool-using conversation for a PM job (Ask), in Converse format."""
    _require_pm_job(job)
    return await converse(
        system=system,
        messages=messages,
        model=model or job_model(job),
        max_tokens=max_tokens,
        tools=tools,
        tool_choice=tool_choice,
        timeout=timeout,
        job=job,
        document_id=document_id,
    )


# ── The app's generic AI entry points ────────────────────────────────────────


async def call_text(
    system: str,
    prompt: str,
    *,
    image_base64: str | None = None,
    image_media_type: str = "image/jpeg",
    model: str | None = None,
    max_tokens: int = 4096,
    timeout: float | None = None,
    job: str | None = None,
    document_id: str | uuid.UUID | None = None,
) -> tuple[str, int]:
    """The Bedrock branch of ``ai_client.call_ai``: returns (text, tokens)."""
    images = [Image.from_base64(image_base64, image_media_type)] if image_base64 else []
    chosen = model or (job_model(job) if job is not None and is_pm_job(job) else None)
    result = await converse(
        system=system,
        messages=[user_message(prompt, images)],
        model=chosen,
        max_tokens=max_tokens,
        timeout=timeout,
        job=job,
        document_id=document_id,
    )
    return result.require_text(), result.usage.total_tokens


def _data_url_image(url: str) -> Image:
    match = re.match(r"^data:([\w.+/-]+);base64,(.*)$", url, re.DOTALL)
    if match is None:
        raise BedrockRequestError("Bedrock takes images as data, not links.")
    return Image.from_base64(match.group(2), match.group(1))


def _openai_content_blocks(content: Any) -> list[dict[str, Any]]:
    if isinstance(content, str):
        return [{"text": content}] if content.strip() else []
    blocks: list[dict[str, Any]] = []
    for part in content or []:
        if not isinstance(part, dict):
            continue
        kind = part.get("type")
        if kind in (None, "text", "input_text") and isinstance(part.get("text"), str):
            if part["text"].strip():
                blocks.append({"text": part["text"]})
        elif kind == "image_url":
            image_url = part.get("image_url")
            url = image_url.get("url") if isinstance(image_url, dict) else image_url
            blocks.append(image_block(_data_url_image(str(url or ""))))
    return blocks


def _tool_arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def openai_messages_to_converse(messages: Sequence[Mapping[str, Any]]) -> tuple[list[str], list[dict[str, Any]]]:
    """Convert OpenAI chat messages to Converse: (extra system texts, messages).

    Tool calls become ``toolUse`` blocks and tool replies become ``toolResult``
    blocks in a user turn. Consecutive turns of one role are merged, because
    Converse wants the roles to alternate.
    """
    systems: list[str] = []
    turns: list[dict[str, Any]] = []

    def add(role: str, blocks: list[dict[str, Any]]) -> None:
        if not blocks:
            return
        if turns and turns[-1]["role"] == role:
            turns[-1]["content"].extend(blocks)
        else:
            turns.append({"role": role, "content": blocks})

    for message in messages:
        role = message.get("role")
        if role == "system":
            text = message.get("content")
            if isinstance(text, str) and text.strip():
                systems.append(text)
        elif role == "user":
            add("user", _openai_content_blocks(message.get("content")))
        elif role == "assistant":
            blocks = _openai_content_blocks(message.get("content"))
            for call in message.get("tool_calls") or []:
                function = call.get("function") or {}
                blocks.append(
                    {
                        "toolUse": {
                            "toolUseId": str(call.get("id") or uuid.uuid4().hex),
                            "name": str(function.get("name") or ""),
                            "input": _tool_arguments(function.get("arguments")),
                        }
                    }
                )
            add("assistant", blocks)
        elif role == "tool":
            content = message.get("content")
            text = content if isinstance(content, str) else json.dumps(content, default=str)
            add(
                "user",
                [
                    {
                        "toolResult": {
                            "toolUseId": str(message.get("tool_call_id") or ""),
                            "content": [{"text": text or "(empty)"}],
                        }
                    }
                ],
            )
    return systems, turns


def openai_tool_to_spec(tool: Mapping[str, Any]) -> dict[str, Any]:
    """An OpenAI function tool as a Converse tool definition."""
    function = tool.get("function") if tool.get("type") == "function" else tool
    function = function if isinstance(function, Mapping) else {}
    parameters = function.get("parameters")
    schema = parameters if isinstance(parameters, Mapping) and parameters else {"type": "object", "properties": {}}
    return tool_spec(str(function.get("name") or ""), schema, str(function.get("description") or ""))


_OPENAI_FINISH = {"tool_use": "tool_calls", "max_tokens": "length", "end_turn": "stop", "stop_sequence": "stop"}


def result_to_openai(result: BedrockResult) -> dict[str, Any]:
    """A Converse answer shaped like an OpenAI chat completion, for the chat's tool loop."""
    message: dict[str, Any] = {"role": "assistant", "content": result.text or None}
    if result.tool_uses:
        message["tool_calls"] = [
            {
                "id": use.id,
                "type": "function",
                "function": {"name": use.name, "arguments": json.dumps(use.input if use.input is not None else {})},
            }
            for use in result.tool_uses
        ]
    usage = result.usage
    return {
        "object": "chat.completion",
        "model": result.model,
        "choices": [{"index": 0, "message": message, "finish_reason": _OPENAI_FINISH.get(result.stop_reason, "stop")}],
        "usage": {
            "prompt_tokens": usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens,
            "completion_tokens": usage.output_tokens,
            "total_tokens": usage.total_tokens,
        },
    }


async def call_openai_tools(
    system: str,
    messages: Sequence[Mapping[str, Any]],
    tools: Sequence[Mapping[str, Any]],
    *,
    model: str | None = None,
    max_tokens: int = 4096,
    timeout: float | None = None,
    job: str | None = None,
) -> tuple[dict[str, Any], int]:
    """The Bedrock branch of ``ai_client.call_ai_tools``: OpenAI shapes in and out."""
    extra_system, turns = openai_messages_to_converse(messages)
    chosen = model or (job_model(job) if job is not None and is_pm_job(job) else None)
    result = await converse(
        system="\n\n".join(part for part in (system, *extra_system) if part),
        messages=turns,
        model=chosen,
        max_tokens=max_tokens,
        tools=[openai_tool_to_spec(t) for t in tools] or None,
        timeout=timeout,
        job=job,
    )
    return result_to_openai(result), result.usage.total_tokens
