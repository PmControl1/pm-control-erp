"""PM Cost API routes (financials permission management).

Mounted by ModuleLoader at ``/api/v1/pm-cost`` (and legacy ``/api/v1/pm_cost``):
    GET    /projects/{project_id}/financials/           - list grants (admin)
    PUT    /projects/{project_id}/financials/{user_id}  - grant financials (admin)
    DELETE /projects/{project_id}/financials/{user_id}  - revoke financials (admin)
    GET    /projects/{project_id}/financials/me         - caller's own status
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Response, status

from app.dependencies import (
    CurrentUserPayload,
    RequireRole,
    SessionDep,
    verify_project_access,
)
from app.modules.pm_cost.schemas import (
    FinancialsGrantListResponse,
    FinancialsGrantResponse,
    FinancialsStatusResponse,
)
from app.modules.pm_cost.service import MemberFinancialsService, can_see_financials

router = APIRouter(tags=["pm_cost"])


def _get_service(session: SessionDep) -> MemberFinancialsService:
    return MemberFinancialsService(session)


@router.get(
    "/projects/{project_id}/financials/",
    response_model=FinancialsGrantListResponse,
    summary="List project members granted financials permission",
    dependencies=[Depends(RequireRole("admin"))],
)
async def list_project_financials(
    project_id: uuid.UUID,
    service: MemberFinancialsService = Depends(_get_service),
) -> FinancialsGrantListResponse:
    """List every member granted financials permission on *project_id* (admin only)."""
    grants = await service.list_grants(project_id)
    items = [FinancialsGrantResponse.model_validate(g) for g in grants]
    return FinancialsGrantListResponse(items=items, total=len(items))


@router.get(
    "/projects/{project_id}/financials/me",
    response_model=FinancialsStatusResponse,
    summary="Check whether the current user can see financials on this project",
)
async def get_my_financials_status(
    project_id: uuid.UUID,
    payload: CurrentUserPayload,
    session: SessionDep,
) -> FinancialsStatusResponse:
    """Return whether the signed-in caller holds financials permission on *project_id*."""
    user_id = str(payload["sub"])
    await verify_project_access(project_id, user_id, session)
    allowed = await can_see_financials(payload, project_id, session=session)
    return FinancialsStatusResponse(
        project_id=project_id,
        user_id=uuid.UUID(user_id),
        can_see_financials=allowed,
    )


@router.put(
    "/projects/{project_id}/financials/{user_id}",
    response_model=FinancialsGrantResponse,
    summary="Grant financials permission to a project member",
    dependencies=[Depends(RequireRole("admin"))],
)
async def grant_project_financials(
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    payload: CurrentUserPayload,
    service: MemberFinancialsService = Depends(_get_service),
) -> FinancialsGrantResponse:
    """Grant financials permission on *project_id* to *user_id* (admin only, idempotent)."""
    actor_id = uuid.UUID(str(payload["sub"]))
    row = await service.grant(project_id, user_id, granted_by=actor_id)
    return FinancialsGrantResponse.model_validate(row)


@router.delete(
    "/projects/{project_id}/financials/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke financials permission from a project member",
    dependencies=[Depends(RequireRole("admin"))],
)
async def revoke_project_financials(
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    service: MemberFinancialsService = Depends(_get_service),
) -> Response:
    """Revoke financials permission on *project_id* from *user_id* (admin only)."""
    await service.revoke(project_id, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
