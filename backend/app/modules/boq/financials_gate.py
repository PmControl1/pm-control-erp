"""BOQ router financials gate for ``pm_supervision`` deployments.

Under the ``pm_supervision`` deployment workspace profile, every КСС/BOQ
endpoint (including CSV, Excel, PDF and GAEB exports) requires the caller to
hold the per-project financials permission (or be an active admin).

When no ``pm_supervision`` deployment setting is active, this dependency
returns immediately with zero database queries so every existing profile,
test and harness check behaves identically to before.
"""

from __future__ import annotations

import json
import uuid
from typing import TYPE_CHECKING, Any

from fastapi import HTTPException, Request, status
from sqlalchemy import select

from app.config import get_settings
from app.core import deployment_workspace
from app.core.permissions import Role, _resolve_role
from app.database import async_session_factory
from app.dependencies import (
    decode_access_token,
    resolve_api_key_principal,
    verify_user_exists_and_active,
)

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


def _parse_uuid(value: object) -> uuid.UUID | None:
    if isinstance(value, uuid.UUID):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return uuid.UUID(value.strip())
    except (TypeError, ValueError):
        return None


async def _resolve_caller_user(request: Request) -> Any:
    """Authenticate the caller against the live database (Bearer JWT or X-API-Key)."""
    auth_header = request.headers.get("authorization") or ""
    scheme, _, token = auth_header.partition(" ")
    if scheme.lower() == "bearer" and token.strip():
        payload = decode_access_token(token.strip(), get_settings())
        return await verify_user_exists_and_active(
            payload["sub"],
            issued_at=payload.get("iat"),
            session_id=payload.get("sid"),
        )

    if request.headers.get("x-api-key"):
        principal = await resolve_api_key_principal(request)
        return principal.user

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def _collect_target_project_ids(
    request: Request,
    session: AsyncSession,
) -> tuple[set[uuid.UUID], bool]:
    """Return ``(resolved_project_ids, had_unresolved_reference)`` for a BOQ request."""
    project_ids: set[uuid.UUID] = set()
    boq_ids: set[uuid.UUID] = set()
    position_ids: set[uuid.UUID] = set()
    claim_ids: set[uuid.UUID] = set()
    unresolved = False

    def _add_uuid(raw: object, bucket: set[uuid.UUID]) -> None:
        nonlocal unresolved
        if raw is None or raw == "":
            return
        parsed = _parse_uuid(raw)
        if parsed is None:
            unresolved = True
        else:
            bucket.add(parsed)

    # 1. Path parameters (already extracted by Starlette/FastAPI route matching)
    path_params = request.path_params
    if "project_id" in path_params:
        _add_uuid(path_params.get("project_id"), project_ids)
    if "boq_id" in path_params:
        _add_uuid(path_params.get("boq_id"), boq_ids)
    if "other_id" in path_params:
        _add_uuid(path_params.get("other_id"), boq_ids)
    if "position_id" in path_params:
        _add_uuid(path_params.get("position_id"), position_ids)
    if "claim_id" in path_params:
        _add_uuid(path_params.get("claim_id"), claim_ids)

    # 2. Query parameters
    if "project_id" in request.query_params:
        _add_uuid(request.query_params.get("project_id"), project_ids)
    if "boq_id" in request.query_params:
        _add_uuid(request.query_params.get("boq_id"), boq_ids)

    # 3. JSON request body (Starlette caches request._body so FastAPI reads it again cleanly)
    if request.method.upper() in {"POST", "PUT", "PATCH"}:
        content_type = (request.headers.get("content-type") or "").lower()
        if "application/json" in content_type:
            raw_body = await request.body()
            if raw_body:
                try:
                    data = json.loads(raw_body)
                except ValueError:
                    data = None
                if isinstance(data, dict):
                    if "project_id" in data:
                        _add_uuid(data.get("project_id"), project_ids)
                    raw_project_ids = data.get("project_ids")
                    if isinstance(raw_project_ids, list):
                        for item in raw_project_ids:
                            _add_uuid(item, project_ids)
                    if "boq_id" in data:
                        _add_uuid(data.get("boq_id"), boq_ids)
                    for key in ("base_boq_id", "other_boq_id"):
                        if key in data:
                            _add_uuid(data.get(key), boq_ids)
                    raw_boq_ids = data.get("boq_ids")
                    if isinstance(raw_boq_ids, list):
                        for item in raw_boq_ids:
                            _add_uuid(item, boq_ids)
                    if "position_id" in data:
                        _add_uuid(data.get("position_id"), position_ids)
                    raw_position_ids = data.get("position_ids")
                    if isinstance(raw_position_ids, list):
                        for item in raw_position_ids:
                            _add_uuid(item, position_ids)

    # 4. Resolve object IDs to their owning project IDs
    if boq_ids:
        from app.modules.boq.models import BOQ

        rows = (await session.execute(select(BOQ.id, BOQ.project_id).where(BOQ.id.in_(boq_ids)))).all()
        found_boqs = {row[0] for row in rows}
        if len(found_boqs) < len(boq_ids):
            unresolved = True
        for _, pid in rows:
            if pid is not None:
                project_ids.add(pid if isinstance(pid, uuid.UUID) else uuid.UUID(str(pid)))

    if position_ids:
        from app.modules.boq.models import BOQ, Position

        rows = (
            await session.execute(
                select(Position.id, BOQ.project_id)
                .join(BOQ, BOQ.id == Position.boq_id)
                .where(Position.id.in_(position_ids))
            )
        ).all()
        found_positions = {row[0] for row in rows}
        if len(found_positions) < len(position_ids):
            unresolved = True
        for _, pid in rows:
            if pid is not None:
                project_ids.add(pid if isinstance(pid, uuid.UUID) else uuid.UUID(str(pid)))

    if claim_ids:
        from app.modules.contracts.models import Contract, ProgressClaim

        rows = (
            await session.execute(
                select(ProgressClaim.id, Contract.project_id)
                .join(Contract, Contract.id == ProgressClaim.contract_id)
                .where(ProgressClaim.id.in_(claim_ids))
            )
        ).all()
        found_claims = {row[0] for row in rows}
        if len(found_claims) < len(claim_ids):
            unresolved = True
        for _, pid in rows:
            if pid is not None:
                project_ids.add(pid if isinstance(pid, uuid.UUID) else uuid.UUID(str(pid)))

    return project_ids, unresolved


async def require_boq_financials(request: Request) -> None:
    """FastAPI router dependency blocking every BOQ endpoint without financials under ``pm_supervision``."""
    if not deployment_workspace.is_pm_supervision():
        return

    user = await _resolve_caller_user(request)
    if _resolve_role(getattr(user, "role", "") or "") == Role.ADMIN:
        return

    from app.modules.pm_cost.service import can_see_financials, user_has_any_financials

    async with async_session_factory() as session:
        project_ids, unresolved = await _collect_target_project_ids(request, session)

        for pid in project_ids:
            if not await can_see_financials(user, pid, session=session):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Financials permission required to access BOQ endpoints",
                )

        if not project_ids or unresolved:
            if not await user_has_any_financials(session, user):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Financials permission required to access BOQ endpoints",
                )
