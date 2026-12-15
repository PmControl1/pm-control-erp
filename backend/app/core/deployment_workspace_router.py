"""API routes for the deployment-wide workspace profile and screen switches.

Mounted at ``/api/v1`` in :func:`app.main.create_app`:
    GET    /api/v1/deployment-workspace/                    - active setting (any signed-in user)
    PUT    /api/v1/deployment-workspace/                    - set profile / extra screens (admin)
    DELETE /api/v1/deployment-workspace/                    - clear setting, revert to default (admin)
    PUT    /api/v1/deployment-workspace/screens/{screen_key} - switch one hidden screen on/off (admin)
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from app.core import deployment_workspace
from app.core.deployment_workspace import (
    PM_SUPERVISION_PROFILE,
    DeploymentWorkspaceConfig,
    from_row,
    is_known_screen_key,
    load_row,
    normalize_screen_key,
)
from app.core.onboarding_presets import COMPANY_PRESETS
from app.dependencies import CurrentUserPayload, RequireRole, SessionDep, get_current_user_payload

router = APIRouter(tags=["deployment-workspace"])


class DeploymentWorkspaceResponse(BaseModel):
    """Current deployment-wide workspace configuration."""

    configured: bool
    active_profile: str | None = None
    enabled_extra_screens: list[str] = Field(default_factory=list)
    overrides_user_profile: bool = False
    updated_at: str | None = None


class DeploymentWorkspaceUpdate(BaseModel):
    """Admin payload to set the deployment workspace profile and optional extra screens."""

    model_config = ConfigDict(extra="forbid")

    active_profile: str | None = Field(
        default=None,
        description="Company preset key (e.g. 'pm_supervision'), or null to clear the deployment override.",
    )
    enabled_extra_screens: list[str] | None = Field(
        default=None,
        description="Optional list of hidden module/screen keys to switch on for non-admin staff.",
    )


class ToggleScreenRequest(BaseModel):
    """Admin payload to switch a single hidden screen on or off."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool


def _to_response(row: DeploymentWorkspaceConfig | None) -> DeploymentWorkspaceResponse:
    if row is None:
        return DeploymentWorkspaceResponse(
            configured=False,
            active_profile=None,
            enabled_extra_screens=[],
            overrides_user_profile=False,
            updated_at=None,
        )
    profile = (row.active_profile or "").strip() or None
    screens = sorted(
        {normalize_screen_key(s) for s in (row.enabled_extra_screens or []) if isinstance(s, str) and s.strip()}
    )
    configured = profile is not None or bool(screens)
    return DeploymentWorkspaceResponse(
        configured=configured,
        active_profile=profile,
        enabled_extra_screens=screens,
        overrides_user_profile=(profile == PM_SUPERVISION_PROFILE),
        updated_at=row.updated_at.isoformat() if row.updated_at else None,
    )


@router.get(
    "/deployment-workspace/",
    response_model=DeploymentWorkspaceResponse,
    dependencies=[Depends(get_current_user_payload)],
)
@router.get(
    "/deployment-workspace",
    response_model=DeploymentWorkspaceResponse,
    include_in_schema=False,
    dependencies=[Depends(get_current_user_payload)],
)
async def get_deployment_workspace(session: SessionDep) -> DeploymentWorkspaceResponse:
    """Return the active deployment workspace profile and extra switched-on screens."""
    row = await load_row(session)
    return _to_response(row)


@router.put(
    "/deployment-workspace/",
    response_model=DeploymentWorkspaceResponse,
    dependencies=[Depends(RequireRole("admin"))],
)
@router.put(
    "/deployment-workspace",
    response_model=DeploymentWorkspaceResponse,
    include_in_schema=False,
    dependencies=[Depends(RequireRole("admin"))],
)
async def put_deployment_workspace(
    body: DeploymentWorkspaceUpdate,
    session: SessionDep,
    payload: CurrentUserPayload,
) -> DeploymentWorkspaceResponse:
    """Set the deployment workspace profile and (optionally) extra enabled screens (admin only)."""
    profile: str | None = body.active_profile.strip() if isinstance(body.active_profile, str) else None
    if profile == "":
        profile = None
    if profile is not None and profile not in COMPANY_PRESETS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unknown workspace profile: {profile!r}",
        )

    validated_screens: list[str] | None = None
    if body.enabled_extra_screens is not None:
        normalized: list[str] = []
        seen: set[str] = set()
        for raw in body.enabled_extra_screens:
            norm = normalize_screen_key(raw)
            if not is_known_screen_key(norm):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Unknown screen key: {raw!r}",
                )
            if norm not in seen:
                seen.add(norm)
                normalized.append(norm)
        validated_screens = sorted(normalized)

    row = await load_row(session)
    if row is None:
        row = DeploymentWorkspaceConfig(
            active_profile=profile,
            enabled_extra_screens=validated_screens if validated_screens is not None else [],
        )
        session.add(row)
    else:
        if "active_profile" in body.model_fields_set:
            row.active_profile = profile
        if validated_screens is not None:
            row.enabled_extra_screens = validated_screens

    row.updated_by = uuid.UUID(str(payload["sub"]))
    await session.flush()
    await session.commit()

    deployment_workspace.set_current(from_row(row))
    return _to_response(row)


@router.delete(
    "/deployment-workspace/",
    response_model=DeploymentWorkspaceResponse,
    dependencies=[Depends(RequireRole("admin"))],
)
@router.delete(
    "/deployment-workspace",
    response_model=DeploymentWorkspaceResponse,
    include_in_schema=False,
    dependencies=[Depends(RequireRole("admin"))],
)
async def delete_deployment_workspace(session: SessionDep) -> DeploymentWorkspaceResponse:
    """Clear the deployment workspace setting so every user's own profile applies again (admin only)."""
    row = await load_row(session)
    if row is not None:
        await session.delete(row)
        await session.commit()
    deployment_workspace.set_current(None)
    return _to_response(None)


@router.put(
    "/deployment-workspace/screens/{screen_key}",
    response_model=DeploymentWorkspaceResponse,
    dependencies=[Depends(RequireRole("admin"))],
)
@router.put(
    "/deployment-workspace/screens/{screen_key}/",
    response_model=DeploymentWorkspaceResponse,
    include_in_schema=False,
    dependencies=[Depends(RequireRole("admin"))],
)
async def toggle_deployment_workspace_screen(
    screen_key: str,
    body: ToggleScreenRequest,
    session: SessionDep,
    payload: CurrentUserPayload,
) -> DeploymentWorkspaceResponse:
    """Switch one hidden screen on or off for non-admin staff without deleting any module (admin only)."""
    normalized = normalize_screen_key(screen_key)
    if not is_known_screen_key(normalized):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unknown screen key: {screen_key!r}",
        )

    row = await load_row(session)
    if row is None:
        row = DeploymentWorkspaceConfig(active_profile=None, enabled_extra_screens=[])
        session.add(row)

    current_screens = {
        normalize_screen_key(s) for s in (row.enabled_extra_screens or []) if isinstance(s, str) and s.strip()
    }
    if body.enabled:
        current_screens.add(normalized)
    else:
        current_screens.discard(normalized)

    # Assign a fresh list so SQLAlchemy tracks the JSON column mutation.
    row.enabled_extra_screens = sorted(current_screens)
    row.updated_by = uuid.UUID(str(payload["sub"]))
    await session.flush()
    await session.commit()

    deployment_workspace.set_current(from_row(row))
    return _to_response(row)
