"""PM Cost API routes (financials permissions and cost data model).

Mounted by ModuleLoader at ``/api/v1/pm-cost`` (and legacy ``/api/v1/pm_cost``):
    Financials permissions (T03a):
        GET    /projects/{project_id}/financials/
        GET    /projects/{project_id}/financials/me
        PUT    /projects/{project_id}/financials/{user_id}
        DELETE /projects/{project_id}/financials/{user_id}

    Firm catalogues & contragent EIK index (T04a/T04b):
        GET    /activities/
        POST   /activities/                          (admin)
        POST   /activities/paste/preview             (admin)
        POST   /activities/paste/commit              (admin)
        POST   /activities/reorder                   (admin)
        PATCH  /activities/{activity_id}             (admin)
        POST   /activities/{activity_id}/split       (admin)
        GET    /area-kinds/
        POST   /area-kinds/                          (admin)
        POST   /area-kinds/reorder                   (admin)
        PATCH  /area-kinds/{area_kind_id}            (admin)
        POST   /contragent-eiks/                     (admin)
        GET    /contragent-eiks/resolve?eik=...

    Project settings, areas, budget versions & payments (T04a, guarded by financials):
        GET    /projects/{project_id}/settings
        PUT    /projects/{project_id}/settings
        GET    /projects/{project_id}/areas/
        POST   /projects/{project_id}/areas/
        PATCH  /projects/{project_id}/areas/{area_id}
        DELETE /projects/{project_id}/areas/{area_id}
        GET    /projects/{project_id}/budget-versions/
        POST   /projects/{project_id}/budget-versions/
        POST   /projects/{project_id}/budget-versions/{version_id}/approve
        POST   /projects/{project_id}/budget-versions/{version_id}/recalculate
        GET    /projects/{project_id}/budget-versions/{version_id}/lines/
        POST   /projects/{project_id}/budget-versions/{version_id}/lines/
        PUT    /projects/{project_id}/budget-versions/{version_id}/contingency
        GET    /projects/{project_id}/payments/
        POST   /projects/{project_id}/payments/
        POST   /projects/{project_id}/payments/{payment_id}/confirm
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.dependencies import (
    CurrentUserPayload,
    RequireRole,
    SessionDep,
    verify_project_access,
)
from app.modules.pm_cost.repository import _UNSET
from app.modules.pm_cost.schemas import (
    ActivityCreate,
    ActivityListResponse,
    ActivityPasteCommitResponse,
    ActivityPastePreviewResponse,
    ActivityPasteRequest,
    ActivityRename,
    ActivityReorderRequest,
    ActivityResponse,
    ActivitySplitRequest,
    ActivitySplitResponse,
    AreaKindCreate,
    AreaKindListResponse,
    AreaKindReorderRequest,
    AreaKindResponse,
    AreaKindUpdate,
    BudgetLineCreate,
    BudgetLineListResponse,
    BudgetLineResponse,
    BudgetVersionCreate,
    BudgetVersionListResponse,
    BudgetVersionRecalculateRequest,
    BudgetVersionResponse,
    ContingencyResponse,
    ContingencyUpsert,
    ContragentEIKCreate,
    ContragentEIKResponse,
    FinancialsGrantListResponse,
    FinancialsGrantResponse,
    FinancialsStatusResponse,
    PaymentCreate,
    PaymentListResponse,
    PaymentResponse,
    ProjectAreaCreate,
    ProjectAreaListResponse,
    ProjectAreaResponse,
    ProjectAreaUpdate,
    ProjectSettingsResponse,
    ProjectSettingsUpsert,
)
from app.modules.pm_cost.service import (
    BudgetVersionService,
    CommercialRecordsService,
    CostCatalogueService,
    MemberFinancialsService,
    can_see_financials,
    require_financials,
)

router = APIRouter(tags=["pm_cost"])


def _get_service(session: SessionDep) -> MemberFinancialsService:
    return MemberFinancialsService(session)


async def _require_project_financials(
    project_id: uuid.UUID,
    payload: CurrentUserPayload,
    session: SessionDep,
) -> uuid.UUID:
    """Verify project membership and project-level financials permission (R7)."""
    user_id = str(payload["sub"])
    await verify_project_access(project_id, user_id, session)
    await require_financials(payload, project_id, session=session)
    return uuid.UUID(user_id)


# ── T03a: Financials permission management ──────────────────────────────────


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


# ── T04a: Firm catalogues & contragent EIK index ────────────────────────────


@router.get(
    "/activities/",
    response_model=ActivityListResponse,
    summary="List firm-wide cost activities",
)
async def list_activities(
    _payload: CurrentUserPayload,
    session: SessionDep,
    active_only: bool = Query(default=False),
) -> ActivityListResponse:
    """List firm-wide activities ordered by sort order and code."""
    rows = await CostCatalogueService(session).list_activities(active_only=active_only)
    items = [ActivityResponse.model_validate(r) for r in rows]
    return ActivityListResponse(items=items, total=len(items))


@router.post(
    "/activities/",
    response_model=ActivityResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a firm-wide cost activity",
    dependencies=[Depends(RequireRole("admin"))],
)
async def create_activity(
    body: ActivityCreate,
    session: SessionDep,
) -> ActivityResponse:
    """Create a new activity node in the firm-wide catalogue (admin only)."""
    row = await CostCatalogueService(session).create_activity(
        code=body.code,
        name=body.name,
        parent_id=body.parent_id,
        sort_order=body.sort_order,
        is_active=body.is_active,
    )
    return ActivityResponse.model_validate(row)


@router.post(
    "/activities/paste/preview",
    response_model=ActivityPastePreviewResponse,
    summary="Preview and validate a tab-separated activity catalogue paste",
    dependencies=[Depends(RequireRole("admin"))],
)
async def preview_activity_paste(
    body: ActivityPasteRequest,
    session: SessionDep,
) -> ActivityPastePreviewResponse:
    """Parse and validate pasted TSV activities without saving (admin only)."""
    result = await CostCatalogueService(session).preview_activity_paste(
        text=body.text,
        rows=[r.model_dump() for r in body.rows] if body.rows is not None else None,
        has_header=body.has_header,
    )
    return ActivityPastePreviewResponse.model_validate(result)


@router.post(
    "/activities/paste/commit",
    response_model=ActivityPasteCommitResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Commit a validated tab-separated activity catalogue paste",
    dependencies=[Depends(RequireRole("admin"))],
)
async def commit_activity_paste(
    body: ActivityPasteRequest,
    session: SessionDep,
) -> ActivityPasteCommitResponse:
    """Create the validated activity tree atomically; refuses if any row has errors (admin only)."""
    created = await CostCatalogueService(session).commit_activity_paste(
        text=body.text,
        rows=[r.model_dump() for r in body.rows] if body.rows is not None else None,
        has_header=body.has_header,
    )
    items = [ActivityResponse.model_validate(r) for r in created]
    return ActivityPasteCommitResponse(items=items, total=len(items))


@router.post(
    "/activities/reorder",
    response_model=ActivityListResponse,
    summary="Reorder firm-wide cost activities",
    dependencies=[Depends(RequireRole("admin"))],
)
async def reorder_activities(
    body: ActivityReorderRequest,
    session: SessionDep,
) -> ActivityListResponse:
    """Assign sequential sort orders to the given activity IDs (admin only)."""
    rows = await CostCatalogueService(session).reorder_activities(body.ordered_ids)
    items = [ActivityResponse.model_validate(r) for r in rows]
    return ActivityListResponse(items=items, total=len(items))


@router.patch(
    "/activities/{activity_id}",
    response_model=ActivityResponse,
    summary="Rename or update a firm-wide cost activity (preserves permanent ID)",
    dependencies=[Depends(RequireRole("admin"))],
)
async def rename_activity(
    activity_id: uuid.UUID,
    body: ActivityRename,
    session: SessionDep,
) -> ActivityResponse:
    """Rename, re-code, reorder or reparent an activity in place (admin only)."""
    parent_arg = body.parent_id if body.update_parent else _UNSET
    row = await CostCatalogueService(session).rename_activity(
        activity_id,
        code=body.code,
        name=body.name,
        parent_id=parent_arg,
        sort_order=body.sort_order,
        is_active=body.is_active,
    )
    return ActivityResponse.model_validate(row)


@router.post(
    "/activities/{activity_id}/split",
    response_model=ActivitySplitResponse,
    summary="Split an active activity into two or more new activities",
    dependencies=[Depends(RequireRole("admin"))],
)
async def split_activity(
    activity_id: uuid.UUID,
    body: ActivitySplitRequest,
    session: SessionDep,
) -> ActivitySplitResponse:
    """Deactivate an activity, create replacement activities, and record ``replaced_by`` (admin only)."""
    replaced, created = await CostCatalogueService(session).split_activity(
        activity_id,
        [t.model_dump() for t in body.targets],
    )
    return ActivitySplitResponse(
        replaced=ActivityResponse.model_validate(replaced),
        created=[ActivityResponse.model_validate(c) for c in created],
    )


@router.get(
    "/area-kinds/",
    response_model=AreaKindListResponse,
    summary="List firm-wide area kinds",
)
async def list_area_kinds(
    _payload: CurrentUserPayload,
    session: SessionDep,
    active_only: bool = Query(default=False),
) -> AreaKindListResponse:
    """List firm-wide measurement area kinds."""
    rows = await CostCatalogueService(session).list_area_kinds(active_only=active_only)
    items = [AreaKindResponse.model_validate(r) for r in rows]
    return AreaKindListResponse(items=items, total=len(items))


@router.post(
    "/area-kinds/",
    response_model=AreaKindResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a firm-wide area kind",
    dependencies=[Depends(RequireRole("admin"))],
)
async def create_area_kind(
    body: AreaKindCreate,
    session: SessionDep,
) -> AreaKindResponse:
    """Create a new firm-wide measurement area kind (admin only)."""
    row = await CostCatalogueService(session).create_area_kind(
        code=body.code,
        name=body.name,
        name_en=body.name_en,
        sort_order=body.sort_order,
        is_active=body.is_active,
        is_default_rzp=body.is_default_rzp,
    )
    return AreaKindResponse.model_validate(row)


@router.post(
    "/area-kinds/reorder",
    response_model=AreaKindListResponse,
    summary="Reorder firm-wide area kinds",
    dependencies=[Depends(RequireRole("admin"))],
)
async def reorder_area_kinds(
    body: AreaKindReorderRequest,
    session: SessionDep,
) -> AreaKindListResponse:
    """Assign sequential sort orders to the given area kind IDs (admin only)."""
    rows = await CostCatalogueService(session).reorder_area_kinds(body.ordered_ids)
    items = [AreaKindResponse.model_validate(r) for r in rows]
    return AreaKindListResponse(items=items, total=len(items))


@router.patch(
    "/area-kinds/{area_kind_id}",
    response_model=AreaKindResponse,
    summary="Update a firm-wide area kind",
    dependencies=[Depends(RequireRole("admin"))],
)
async def update_area_kind(
    area_kind_id: uuid.UUID,
    body: AreaKindUpdate,
    session: SessionDep,
) -> AreaKindResponse:
    """Update an existing firm-wide measurement area kind (admin only)."""
    fields = body.model_dump(exclude_unset=True)
    row = await CostCatalogueService(session).update_area_kind(area_kind_id, **fields)
    return AreaKindResponse.model_validate(row)


@router.post(
    "/contragent-eiks/",
    response_model=ContragentEIKResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a validated Bulgarian EIK against a contact",
    dependencies=[Depends(RequireRole("admin"))],
)
async def register_contragent_eik(
    body: ContragentEIKCreate,
    session: SessionDep,
) -> ContragentEIKResponse:
    """Validate, normalise, and index a Bulgarian EIK against an existing contact (admin only)."""
    row = await CostCatalogueService(session).register_contragent_eik(
        raw_eik=body.eik,
        contact_id=body.contact_id,
    )
    return ContragentEIKResponse.model_validate(row)


@router.get(
    "/contragent-eiks/resolve",
    response_model=ContragentEIKResponse,
    summary="Resolve a Bulgarian EIK (with or without BG prefix / spaces) to its contragent",
)
async def resolve_contragent_eik(
    _payload: CurrentUserPayload,
    session: SessionDep,
    eik: str = Query(..., min_length=1, max_length=32),
) -> ContragentEIKResponse:
    """Validate and resolve a Bulgarian EIK to its indexed contact."""
    row = await CostCatalogueService(session).resolve_contragent_eik(eik)
    return ContragentEIKResponse.model_validate(row)


# ── T04a: Project settings, areas, budgets & payments ───────────────────────


@router.get(
    "/projects/{project_id}/settings",
    response_model=ProjectSettingsResponse,
    summary="Get PM Control cost settings for a project",
)
async def get_project_settings(
    project_id: uuid.UUID,
    payload: CurrentUserPayload,
    session: SessionDep,
) -> ProjectSettingsResponse:
    await _require_project_financials(project_id, payload, session)
    row = await BudgetVersionService(session).get_settings(project_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project settings not configured")
    return ProjectSettingsResponse.model_validate(row)


@router.put(
    "/projects/{project_id}/settings",
    response_model=ProjectSettingsResponse,
    summary="Create or update PM Control cost settings for a project",
)
async def upsert_project_settings(
    project_id: uuid.UUID,
    body: ProjectSettingsUpsert,
    payload: CurrentUserPayload,
    session: SessionDep,
) -> ProjectSettingsResponse:
    await _require_project_financials(project_id, payload, session)
    row = await BudgetVersionService(session).upsert_settings(
        project_id,
        currency=body.currency,
        rzp_area_kind_id=body.rzp_area_kind_id,
        building_type_tag=body.building_type_tag,
        start_date=body.start_date,
        end_date=body.end_date,
        is_complete=body.is_complete,
    )
    return ProjectSettingsResponse.model_validate(row)


@router.get(
    "/projects/{project_id}/areas/",
    response_model=ProjectAreaListResponse,
    summary="List measured areas for a project",
)
async def list_project_areas(
    project_id: uuid.UUID,
    payload: CurrentUserPayload,
    session: SessionDep,
) -> ProjectAreaListResponse:
    await _require_project_financials(project_id, payload, session)
    rows = await BudgetVersionService(session).list_areas(project_id)
    items = [ProjectAreaResponse.model_validate(r) for r in rows]
    return ProjectAreaListResponse(items=items, total=len(items))


@router.post(
    "/projects/{project_id}/areas/",
    response_model=ProjectAreaResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a measured area entry to a project",
)
async def create_project_area(
    project_id: uuid.UUID,
    body: ProjectAreaCreate,
    payload: CurrentUserPayload,
    session: SessionDep,
) -> ProjectAreaResponse:
    await _require_project_financials(project_id, payload, session)
    row = await BudgetVersionService(session).create_area(
        project_id=project_id,
        area_kind_id=body.area_kind_id,
        area_m2=body.area_m2,
        label=body.label,
    )
    return ProjectAreaResponse.model_validate(row)


@router.patch(
    "/projects/{project_id}/areas/{area_id}",
    response_model=ProjectAreaResponse,
    summary="Update a project area entry",
)
async def update_project_area(
    project_id: uuid.UUID,
    area_id: uuid.UUID,
    body: ProjectAreaUpdate,
    payload: CurrentUserPayload,
    session: SessionDep,
) -> ProjectAreaResponse:
    await _require_project_financials(project_id, payload, session)
    row = await BudgetVersionService(session).update_area(
        project_id,
        area_id,
        area_kind_id=body.area_kind_id,
        label=body.label,
        area_m2=body.area_m2,
    )
    return ProjectAreaResponse.model_validate(row)


@router.delete(
    "/projects/{project_id}/areas/{area_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a project area entry",
)
async def delete_project_area(
    project_id: uuid.UUID,
    area_id: uuid.UUID,
    payload: CurrentUserPayload,
    session: SessionDep,
) -> Response:
    await _require_project_financials(project_id, payload, session)
    await BudgetVersionService(session).delete_area(project_id, area_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/projects/{project_id}/budget-versions/",
    response_model=BudgetVersionListResponse,
    summary="List budget versions for a project",
)
async def list_budget_versions(
    project_id: uuid.UUID,
    payload: CurrentUserPayload,
    session: SessionDep,
) -> BudgetVersionListResponse:
    await _require_project_financials(project_id, payload, session)
    rows = await BudgetVersionService(session).list_versions(project_id)
    items = [BudgetVersionResponse.model_validate(r) for r in rows]
    return BudgetVersionListResponse(items=items, total=len(items))


@router.post(
    "/projects/{project_id}/budget-versions/",
    response_model=BudgetVersionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a draft budget version",
)
async def create_budget_version(
    project_id: uuid.UUID,
    body: BudgetVersionCreate,
    payload: CurrentUserPayload,
    session: SessionDep,
) -> BudgetVersionResponse:
    await _require_project_financials(project_id, payload, session)
    row = await BudgetVersionService(session).create_version(
        project_id=project_id,
        name=body.name,
        kind=body.kind,
        created_from_version_id=body.created_from_version_id,
        created_from_reference_project_id=body.created_from_reference_project_id,
    )
    return BudgetVersionResponse.model_validate(row)


@router.post(
    "/projects/{project_id}/budget-versions/{version_id}/approve",
    response_model=BudgetVersionResponse,
    summary="Approve a draft budget version and freeze basis quantities and RZP area",
)
async def approve_budget_version(
    project_id: uuid.UUID,
    version_id: uuid.UUID,
    payload: CurrentUserPayload,
    session: SessionDep,
) -> BudgetVersionResponse:
    actor_id = await _require_project_financials(project_id, payload, session)
    row = await BudgetVersionService(session).approve_version(
        version_id,
        approved_by=actor_id,
        project_id=project_id,
    )
    return BudgetVersionResponse.model_validate(row)


@router.post(
    "/projects/{project_id}/budget-versions/{version_id}/recalculate",
    response_model=BudgetVersionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new draft version recalculated from current project areas",
)
async def recalculate_budget_version(
    project_id: uuid.UUID,
    version_id: uuid.UUID,
    body: BudgetVersionRecalculateRequest,
    payload: CurrentUserPayload,
    session: SessionDep,
) -> BudgetVersionResponse:
    await _require_project_financials(project_id, payload, session)
    row = await BudgetVersionService(session).recalculate_from_current_areas(
        version_id,
        project_id=project_id,
        name=body.name,
        kind=body.kind,
    )
    return BudgetVersionResponse.model_validate(row)


@router.get(
    "/projects/{project_id}/budget-versions/{version_id}/lines/",
    response_model=BudgetLineListResponse,
    summary="List lines of a budget version",
)
async def list_budget_lines(
    project_id: uuid.UUID,
    version_id: uuid.UUID,
    payload: CurrentUserPayload,
    session: SessionDep,
) -> BudgetLineListResponse:
    await _require_project_financials(project_id, payload, session)
    rows = await BudgetVersionService(session).list_lines_with_activity(project_id, version_id)
    items = [
        BudgetLineResponse.model_validate(line).model_copy(
            update={"activity_code": activity.code, "activity_name": activity.name}
        )
        for line, activity in rows
    ]
    return BudgetLineListResponse(items=items, total=len(items))


@router.post(
    "/projects/{project_id}/budget-versions/{version_id}/lines/",
    response_model=BudgetLineResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a line to a draft budget version",
)
async def add_budget_line(
    project_id: uuid.UUID,
    version_id: uuid.UUID,
    body: BudgetLineCreate,
    payload: CurrentUserPayload,
    session: SessionDep,
) -> BudgetLineResponse:
    await _require_project_financials(project_id, payload, session)
    row = await BudgetVersionService(session).add_line(
        project_id,
        version_id,
        activity_id=body.activity_id,
        label=body.label,
        sort_order=body.sort_order,
        basis_type=body.basis_type,
        basis_area_kind_ids=body.basis_area_kind_ids,
        basis_quantity=body.basis_quantity,
        basis_unit=body.basis_unit,
        rate=body.rate,
        typed_amount=body.typed_amount,
        rate_source_type=body.rate_source_type,
        rate_source_id=body.rate_source_id,
        rate_source_label=body.rate_source_label,
        source_rate=body.source_rate,
        note=body.note,
    )
    return BudgetLineResponse.model_validate(row)


@router.put(
    "/projects/{project_id}/budget-versions/{version_id}/contingency",
    response_model=ContingencyResponse,
    summary="Set contingency percentage on a draft budget version",
)
async def set_budget_contingency(
    project_id: uuid.UUID,
    version_id: uuid.UUID,
    body: ContingencyUpsert,
    payload: CurrentUserPayload,
    session: SessionDep,
) -> ContingencyResponse:
    await _require_project_financials(project_id, payload, session)
    row = await BudgetVersionService(session).set_contingency(project_id, version_id, body.percentage)
    return ContingencyResponse.model_validate(row)


@router.get(
    "/projects/{project_id}/payments/",
    response_model=PaymentListResponse,
    summary="List payments recorded on a project",
)
async def list_payments(
    project_id: uuid.UUID,
    payload: CurrentUserPayload,
    session: SessionDep,
    commitment_id: uuid.UUID | None = Query(default=None),
) -> PaymentListResponse:
    await _require_project_financials(project_id, payload, session)
    rows = await CommercialRecordsService(session).list_payments(project_id, commitment_id=commitment_id)
    items = [PaymentResponse.model_validate(r) for r in rows]
    return PaymentListResponse(items=items, total=len(items))


@router.post(
    "/projects/{project_id}/payments/",
    response_model=PaymentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record a draft gross bank payment",
)
async def create_payment(
    project_id: uuid.UUID,
    body: PaymentCreate,
    payload: CurrentUserPayload,
    session: SessionDep,
) -> PaymentResponse:
    await _require_project_financials(project_id, payload, session)
    row = await CommercialRecordsService(session).create_payment(
        project_id=project_id,
        commitment_id=body.commitment_id,
        contragent_id=body.contragent_id,
        payment_date=body.payment_date,
        gross=body.gross,
        vat_treatment=body.vat_treatment,
        typed_vat_rate=body.typed_vat_rate,
        currency=body.currency,
        is_advance=body.is_advance,
        is_opening=body.is_opening,
        document_id=body.document_id,
    )
    return PaymentResponse.model_validate(row)


@router.post(
    "/projects/{project_id}/payments/{payment_id}/confirm",
    response_model=PaymentResponse,
    summary="Derive net/VAT per budget rules 6.1 and confirm a payment",
)
async def confirm_payment(
    project_id: uuid.UUID,
    payment_id: uuid.UUID,
    payload: CurrentUserPayload,
    session: SessionDep,
) -> PaymentResponse:
    await _require_project_financials(project_id, payload, session)
    row = await CommercialRecordsService(session).confirm_payment(payment_id, project_id=project_id)
    return PaymentResponse.model_validate(row)
