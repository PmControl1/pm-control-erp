"""Deployment switches for work that leaves the server.

A staging copy of the office deployment runs on a copy of its database, and
that copy holds the provider API keys users saved in Settings > AI and the
connector sources admins registered. Left as they are, staging would spend
the office's AI budget, send its documents to a model provider, and import
from its folders. ``deploy/pmpm/docker-compose.staging.yml`` turns the
switches below off, and ``deploy/pmpm/STAGING.md`` lists them.

Outbound email has its own switch already: ``EMAIL_BACKEND`` (``app.core.email``).

Each check reads the cached settings, so it costs nothing on the normal path,
and it runs before a request is built: when a switch is off no key, prompt or
file leaves the process.
"""

from __future__ import annotations

from app.config import get_settings

MODEL_CALLS_OFF_MESSAGE = (
    "AI model calls are switched off on this server (MODEL_CALLS_ENABLED=false), "
    "so nothing was sent to the AI provider."
)
CONNECTOR_SYNC_OFF_MESSAGE = (
    "Connector sync is switched off on this server (CONNECTOR_SYNC_ENABLED=false), so the source was not read."
)


class ModelCallsDisabledError(ValueError):
    """A call to a language or speech model provider was refused by configuration.

    A ``ValueError`` on purpose: the AI features already treat ``ValueError``
    from ``app.modules.ai.ai_client`` as a provider refusal with a message for
    the user (a bad key, a rate limit), so this one reaches the user the same
    way instead of surfacing as a server error.
    """

    def __init__(self) -> None:
        super().__init__(MODEL_CALLS_OFF_MESSAGE)


class ConnectorSyncDisabledError(RuntimeError):
    """A connector source sync was refused by configuration."""

    def __init__(self) -> None:
        super().__init__(CONNECTOR_SYNC_OFF_MESSAGE)


def model_calls_enabled() -> bool:
    """Whether this deployment may call language and speech model providers."""
    return bool(get_settings().model_calls_enabled)


def ensure_model_calls_enabled() -> None:
    """Refuse a model provider call when ``MODEL_CALLS_ENABLED`` is false.

    Raises:
        ModelCallsDisabledError: When model calls are switched off.
    """
    if not model_calls_enabled():
        raise ModelCallsDisabledError


def ensure_connector_sync_enabled() -> None:
    """Refuse a connector source sync when ``CONNECTOR_SYNC_ENABLED`` is false.

    Raises:
        ConnectorSyncDisabledError: When connector sync is switched off.
    """
    if not get_settings().connector_sync_enabled:
        raise ConnectorSyncDisabledError
