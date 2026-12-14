"""Outer API gate for ``pm_supervision`` deployments.

Pure-ASGI middleware (avoids ``BaseHTTPMiddleware`` SSE streaming interference
and covers WebSocket handshakes as well as HTTP requests).

When the deployment workspace setting is ``pm_supervision``:
- Requests outside ``/api/...`` (SPA frontend pages and assets) pass through.
- Requests whose normalised API path matches the allowlist (the
  ``pm_supervision`` preset's modules, any extra screens switched on by an
  admin, and the core endpoints required by the frontend shell) pass through
  with zero database queries.
- All other ``/api/...`` requests verify the caller against the live database:
  active admins pass through; non-admin staff and unauthenticated callers
  receive HTTP 403 (invalid/expired credentials receive HTTP 401 so admin
  clients can refresh expired tokens).

When no ``pm_supervision`` deployment setting is stored, every request passes
through immediately with zero overhead.
"""

from __future__ import annotations

import logging
from urllib.parse import parse_qs

from fastapi import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import get_settings
from app.core import deployment_workspace
from app.core.permissions import Role, _resolve_role
from app.dependencies import (
    decode_access_token,
    resolve_api_key_principal,
    verify_user_exists_and_active,
)

logger = logging.getLogger(__name__)

_FORBIDDEN_DETAIL = "This endpoint is not enabled in the active workspace profile."


def _header_value(scope: Scope, name: bytes) -> str | None:
    target = name.lower()
    for raw_key, raw_val in scope.get("headers") or ():
        if raw_key.lower() == target:
            return str(raw_val.decode("latin-1", "ignore"))
    return None


def _extract_bearer(scope: Scope) -> str | None:
    auth = _header_value(scope, b"authorization")
    if auth:
        scheme, _, param = auth.partition(" ")
        if scheme.lower() == "bearer" and param.strip():
            return param.strip()
    if scope.get("type") == "websocket":
        qs = (scope.get("query_string") or b"").decode("latin-1", "ignore")
        tokens = parse_qs(qs).get("token")
        if tokens and tokens[0].strip():
            return str(tokens[0].strip())
    return None


async def _check_admin_caller(scope: Scope) -> tuple[bool, int, str]:
    """Verify whether the request comes from an active DB-verified admin.

    Returns ``(is_admin, refusal_status_code, refusal_detail)``.
    """
    token = _extract_bearer(scope)
    if token is not None:
        try:
            payload = decode_access_token(token, get_settings())
            user = await verify_user_exists_and_active(
                payload["sub"],
                issued_at=payload.get("iat"),
                session_id=payload.get("sid"),
            )
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, str) else "Authentication required"
            return False, exc.status_code, detail
        except Exception:
            logger.exception("Deployment workspace gate failed while verifying Bearer caller")
            return False, 503, "Authentication service temporarily unavailable"

        if _resolve_role(getattr(user, "role", "") or "") == Role.ADMIN:
            return True, 200, ""
        return False, 403, _FORBIDDEN_DETAIL

    if _header_value(scope, b"x-api-key") is not None and scope.get("type") == "http":
        try:
            principal = await resolve_api_key_principal(Request(scope))
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, str) else "Invalid API key"
            return False, exc.status_code, detail
        except Exception:
            logger.exception("Deployment workspace gate failed while verifying API key caller")
            return False, 503, "Authentication service temporarily unavailable"

        if _resolve_role(getattr(principal.user, "role", "") or "") == Role.ADMIN:
            return True, 200, ""
        return False, 403, _FORBIDDEN_DETAIL

    return False, 403, _FORBIDDEN_DETAIL


class DeploymentWorkspaceGateMiddleware:
    """Block non-allowlisted API prefixes for non-admin callers under ``pm_supervision``."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        scope_type = scope.get("type")
        if scope_type not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return

        ws = deployment_workspace.current()
        if ws is None or not ws.is_pm_supervision:
            await self.app(scope, receive, send)
            return

        if scope_type == "http" and (scope.get("method") or "").upper() == "OPTIONS":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if deployment_workspace.is_api_path_allowed(path, ws):
            await self.app(scope, receive, send)
            return

        is_admin, status_code, detail = await _check_admin_caller(scope)
        if is_admin:
            await self.app(scope, receive, send)
            return

        if scope_type == "websocket":
            await send({"type": "websocket.close", "code": 4401 if status_code == 401 else 4403})
            return

        headers = {"WWW-Authenticate": "Bearer"} if status_code == 401 else None
        response = JSONResponse(status_code=status_code, content={"detail": detail}, headers=headers)
        await response(scope, receive, send)
