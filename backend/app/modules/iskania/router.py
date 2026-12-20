"""Payment-request API, mounted by the module loader under ``/api/v1/iskania``.

Every route that touches a project, a batch, a request or a file checks the
caller's access to that project (``verify_project_access``, which answers 404
for both "missing" and "not yours"), on top of the permission named on the
route. Sidebar visibility grants nothing.

    GET    /status                                 module state for the screen
    GET    /projects                               profiles the caller may use
    GET    /projects/{project_id}/settings         one profile (admin)
    PUT    /projects/{project_id}/settings         save a new profile version (admin)
    POST   /projects/{project_id}/template         upload the register workbook (admin)
    POST   /projects/{project_id}/logo             upload a logo or project photo (admin)
    POST   /projects/{project_id}/sample           generate a sample cover and workbook copy (admin)
    GET    /projects/{project_id}/sample/{kind}    download the sample (admin)
    POST   /projects/{project_id}/verify           record the administrator's check (admin)
    POST   /projects/{project_id}/enable           enable or disable for engineers (admin)
    POST   /self-test                              read a synthetic page with the configured model (admin)
    POST   /batches                                upload PDFs for one project
    GET    /batches                                open and recent uploads
    GET    /batches/{id}                           progress, pages, proposed requests
    POST   /batches/{id}/retry | /cancel
    GET    /batches/{id}/pages/{page_id}/image     preview or thumbnail of a page
    POST   /batches/{id}/pages/{page_id}/assign    move a page between requests
    POST   /batches/{id}/requests                  add an empty request for manual entry
    POST   /batches/{id}/export                    ZIP of PDFs and the cumulative workbook copy
    GET    /batches/{id}/export/{kind}             download them
    GET    /requests                               the register of requests
    GET    /requests/{id}                          one request with evidence
    PATCH  /requests/{id}                          corrections, page order, acknowledgements
    POST   /requests/{id}/confirm                  issue once (idempotent)
    POST   /requests/{id}/outputs/retry            re-run outputs that failed
    POST   /requests/{id}/reopen                   reopen an issued request for correction
    GET    /requests/{id}/files/{kind}             pdf | cover | xlsx
    POST   /requests/{id}/signed-cover             upload the signed first page
    POST   /requests/{id}/signed-cover/{cid}/accept  replace the cover with it
"""

from __future__ import annotations

import io
import uuid
import zipfile
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status

from app.config import get_settings
from app.core.content_disposition import attachment_disposition
from app.core.storage import get_storage_backend
from app.dependencies import (
    CurrentUserId,
    CurrentUserPayload,
    RequirePermission,
    RequireRole,
    SessionDep,
    verify_project_access,
)
from app.modules.iskania import keys
from app.modules.iskania.errors import refuse
from app.modules.iskania.jobs import schedule
from app.modules.iskania.models import IskaniaBatch, IskaniaProfile, IskaniaRequest
from app.modules.iskania.outputs import run_pending_outputs
from app.modules.iskania.reconcile import open_blockers
from app.modules.iskania.schemas import (
    AssignPageBody,
    BatchFile,
    BatchListItem,
    BatchListResponse,
    BatchResponse,
    ConfirmBody,
    EnableBody,
    ExportResponse,
    OutputState,
    PageState,
    ProfileConfig,
    ProfileListResponse,
    ProfileResponse,
    ProfileUpdate,
    RegisterItem,
    RegisterListResponse,
    RequestResponse,
    RequestSummary,
    RequestUpdate,
    SelfTestResponse,
    SignedCoverAccept,
    StatusResponse,
    VerifyBody,
)
from app.modules.iskania.service import IskaniaService, readiness, usable

router = APIRouter()

MAX_TEMPLATE_BYTES = 30 * 1024 * 1024
MAX_IMAGE_BYTES = 15 * 1024 * 1024


def _service(session: SessionDep) -> IskaniaService:
    return IskaniaService(session)


ServiceDep = Annotated[IskaniaService, Depends(_service)]


async def _check_project(service: IskaniaService, project_id: uuid.UUID, user_id: str) -> None:
    """The project boundary. Answers 404 for both "missing" and "not yours"."""
    await verify_project_access(project_id, user_id, service.session)


async def _batch_for(
    service: IskaniaService, batch_id: uuid.UUID, user_id: str, *, for_update: bool = False
) -> IskaniaBatch:
    """Load a batch and check the caller's access to its project before anything else."""
    batch = await service.repo.get_batch(batch_id, for_update=for_update)
    if batch is None:
        raise refuse(status.HTTP_404_NOT_FOUND, "not_found", "Not found")
    await verify_project_access(batch.project_id, user_id, service.session)
    return batch


async def _request_for(
    service: IskaniaService, request_id: uuid.UUID, user_id: str, *, for_update: bool = False
) -> IskaniaRequest:
    """Load a request and check the caller's access to its project before anything else."""
    req = await service.repo.get_request(request_id, for_update=for_update)
    if req is None:
        raise refuse(status.HTTP_404_NOT_FOUND, "not_found", "Not found")
    await verify_project_access(req.project_id, user_id, service.session)
    return req


def _is_admin(payload: dict[str, Any]) -> bool:
    return payload.get("role") == "admin"


def _file(data: bytes, filename: str, media_type: str, *, inline: bool = False) -> Response:
    return Response(
        content=data,
        media_type=media_type,
        headers={
            "Content-Disposition": attachment_disposition(filename, inline=inline),
            "Cache-Control": "private, no-store",
        },
    )


async def _read_upload(file: UploadFile, limit: int) -> bytes:
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise refuse(
            status.HTTP_413_CONTENT_TOO_LARGE, "file_too_large", "The file is too large", max_mb=limit // (1024 * 1024)
        )
    if not data:
        raise refuse(status.HTTP_400_BAD_REQUEST, "file_empty", "The file is empty")
    return data


def _safe_name(text: str) -> str:
    keep = "".join(ch if ch.isalnum() or ch in " ._-" else " " for ch in text)
    return " ".join(keep.split())[:120] or "iskane"


# ── Status ───────────────────────────────────────────────────────────────────


@router.get("/status", response_model=StatusResponse, summary="Module state for the screen")
async def get_status(payload: CurrentUserPayload, service: ServiceDep) -> StatusResponse:
    s = get_settings()
    available, reason = service.extraction_state()
    return StatusResponse(
        enabled=s.iskania_enabled,
        extraction_available=available,
        extraction_reason=reason,
        external_processing=s.iskania_allow_external_processing,
        key_configured=bool(s.iskania_anthropic_api_key and s.iskania_anthropic_api_key.get_secret_value()),
        model=s.iskania_model,
        register_mode=s.iskania_register_mode,
        is_admin=_is_admin(payload),
        max_files=s.iskania_max_files,
        max_pages=s.iskania_max_pages,
        max_file_mb=s.iskania_max_file_mb,
    )


# ── Project profiles ─────────────────────────────────────────────────────────


def _profile_response(profile: IskaniaProfile | None, project_id: uuid.UUID, name: str) -> ProfileResponse:
    if profile is None:
        return ProfileResponse(project_id=project_id, project_name=name, readiness=readiness(None))
    verification = {k: v for k, v in (profile.verification or {}).items() if not k.endswith("_key")}
    verification["has_sample_cover"] = bool((profile.verification or {}).get("sample_cover_key"))
    verification["has_sample_workbook"] = bool((profile.verification or {}).get("sample_workbook_key"))
    return ProfileResponse(
        project_id=profile.project_id,
        project_name=name,
        version=profile.version,
        enabled=profile.enabled,
        verified=profile.verified_at is not None,
        usable=usable(profile),
        config=ProfileConfig.model_validate(profile.config or {}),
        template_filename=profile.template_filename,
        has_template=bool(profile.template_key),
        has_logo=bool(profile.logo_key),
        verification=verification,
        verified_at=profile.verified_at,
        readiness=readiness(profile),
        updated_at=profile.created_at,
    )


@router.get("/projects", response_model=ProfileListResponse, summary="Projects the caller may use")
async def list_projects(
    payload: CurrentUserPayload,
    user_id: CurrentUserId,
    service: ServiceDep,
    _perm: None = Depends(RequirePermission("finance.read")),
) -> ProfileListResponse:
    rows = await service.list_profiles(user_id, _is_admin(payload))
    items = [_profile_response(p, p.project_id, name) for p, name in rows]
    items.sort(key=lambda i: i.project_name.casefold())
    return ProfileListResponse(items=items, total=len(items), offset=0, limit=len(items) or 1)


async def _admin_project(service: IskaniaService, project_id: uuid.UUID, user_id: str) -> str:
    await _check_project(service, project_id, user_id)
    names = await service.repo.project_names({project_id})
    return names.get(project_id, "")


@router.get(
    "/projects/{project_id}/settings",
    response_model=ProfileResponse,
    dependencies=[Depends(RequireRole("admin"))],
    summary="One project's payment-request settings",
)
async def get_project_settings(project_id: uuid.UUID, user_id: CurrentUserId, service: ServiceDep) -> ProfileResponse:
    name = await _admin_project(service, project_id, user_id)
    return _profile_response(await service.repo.current_profile(project_id), project_id, name)


@router.put(
    "/projects/{project_id}/settings",
    response_model=ProfileResponse,
    dependencies=[Depends(RequireRole("admin"))],
    summary="Save a new version of a project's settings",
    description="Every save is a new version. A changed configuration has to be verified again before engineers can use it.",
)
async def put_project_settings(
    project_id: uuid.UUID, body: ProfileUpdate, user_id: CurrentUserId, service: ServiceDep
) -> ProfileResponse:
    name = await _admin_project(service, project_id, user_id)
    profile = await service.save_profile(project_id, body.config, user_id)
    return _profile_response(profile, project_id, name)


@router.post(
    "/projects/{project_id}/template", response_model=ProfileResponse, dependencies=[Depends(RequireRole("admin"))]
)
async def upload_template(
    project_id: uuid.UUID, user_id: CurrentUserId, service: ServiceDep, file: UploadFile = File(...)
) -> ProfileResponse:
    name = await _admin_project(service, project_id, user_id)
    data = await _read_upload(file, MAX_TEMPLATE_BYTES)
    profile = await service.store_template(project_id, data, file.filename or "register.xlsx", user_id)
    return _profile_response(profile, project_id, name)


@router.post(
    "/projects/{project_id}/logo", response_model=ProfileResponse, dependencies=[Depends(RequireRole("admin"))]
)
async def upload_logo(
    project_id: uuid.UUID, user_id: CurrentUserId, service: ServiceDep, file: UploadFile = File(...)
) -> ProfileResponse:
    name = await _admin_project(service, project_id, user_id)
    data = await _read_upload(file, MAX_IMAGE_BYTES)
    profile = await service.store_logo(project_id, data, user_id)
    return _profile_response(profile, project_id, name)


@router.post("/projects/{project_id}/sample", dependencies=[Depends(RequireRole("admin"))])
async def generate_sample(project_id: uuid.UUID, user_id: CurrentUserId, service: ServiceDep) -> dict[str, Any]:
    await _admin_project(service, project_id, user_id)
    return await service.generate_sample(project_id, user_id)


@router.get("/projects/{project_id}/sample/{kind}", dependencies=[Depends(RequireRole("admin"))])
async def download_sample(project_id: uuid.UUID, kind: str, user_id: CurrentUserId, service: ServiceDep) -> Response:
    await _admin_project(service, project_id, user_id)
    profile = await service.repo.current_profile(project_id)
    key_name = {"cover": "sample_cover_key", "workbook": "sample_workbook_key"}.get(kind)
    key = (profile.verification or {}).get(key_name or "") if profile else None
    if not key:
        raise refuse(status.HTTP_404_NOT_FOUND, "not_found", "No sample yet")
    data = await get_storage_backend().get(key)
    if kind == "cover":
        return _file(data, "obrazets-iskane.pdf", "application/pdf", inline=True)
    return _file(data, "obrazets-registar.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@router.post(
    "/projects/{project_id}/verify", response_model=ProfileResponse, dependencies=[Depends(RequireRole("admin"))]
)
async def verify_project(
    project_id: uuid.UUID, body: VerifyBody, user_id: CurrentUserId, service: ServiceDep
) -> ProfileResponse:
    name = await _admin_project(service, project_id, user_id)
    profile = await service.verify_profile(project_id, body, user_id)
    return _profile_response(profile, project_id, name)


@router.post(
    "/projects/{project_id}/enable", response_model=ProfileResponse, dependencies=[Depends(RequireRole("admin"))]
)
async def enable_project(
    project_id: uuid.UUID, body: EnableBody, user_id: CurrentUserId, service: ServiceDep
) -> ProfileResponse:
    name = await _admin_project(service, project_id, user_id)
    profile = await service.set_enabled(project_id, body.enabled)
    return _profile_response(profile, project_id, name)


@router.post("/self-test", response_model=SelfTestResponse, dependencies=[Depends(RequireRole("admin"))])
async def self_test(service: ServiceDep) -> SelfTestResponse:
    """Read one page the server draws itself. No uploaded document is involved."""
    from app.modules.iskania.selftest import run_self_test

    return await run_self_test(service.settings)


# ── Batches ──────────────────────────────────────────────────────────────────


async def _batch_response(service: IskaniaService, batch: IskaniaBatch) -> BatchResponse:
    names = await service.repo.project_names({batch.project_id})
    requests = await service.repo.batch_requests(batch.id)
    return BatchResponse(
        id=batch.id,
        project_id=batch.project_id,
        project_name=names.get(batch.project_id, ""),
        status=batch.status,
        stage=batch.stage,
        progress=batch.progress,
        attempt=batch.attempt,
        extraction=batch.extraction,
        error_code=batch.error_code,
        safe_error=batch.safe_error,
        files=[
            BatchFile(**{k: f[k] for k in ("file_index", "name", "sha256", "page_count", "size")})
            for f in batch.files or []
        ],
        pages=[
            PageState(
                page_id=p["page_id"],
                file_index=p["file_index"],
                page_index=p["page_index"],
                file_name=p.get("file_name", ""),
                width=p.get("width", 0),
                height=p.get("height", 0),
                doc_type=p.get("doc_type", ""),
                rotation_suggested=int(p.get("rotation_suggested") or 0),
                request_id=p.get("request_id"),
                state=p.get("state", "held"),
                reason=p.get("reason", ""),
                candidates=[c for c in p.get("candidates") or []],
                has_preview=bool((p.get("images") or {}).get("preview")),
            )
            for p in sorted(batch.pages or [], key=lambda x: x.get("order", 0))
        ],
        requests=[
            RequestSummary(
                id=r.id,
                packet_index=r.packet_index,
                status=r.status,
                supplier_name=r.supplier_name,
                invoice_number=r.invoice_number,
                payable=r.payable,
                currency=r.currency,
                number_display=r.number_display,
                draft_reference=r.draft_reference,
                blockers=len(open_blockers(r.disagreements or [])),
                review_flags=list(r.review_flags or []),
            )
            for r in requests
            if r.status != "cancelled"
        ],
        warnings=list(batch.warnings or []),
        usage=_usage_summary(batch.usage or {}),
        export={k: v for k, v in (batch.export or {}).items() if not k.endswith("_key")},
        created_by=batch.created_by,
        created_at=batch.created_at,
        updated_at=batch.updated_at,
    )


def _usage_summary(usage: dict[str, Any]) -> dict[str, Any]:
    calls = [c for k in ("read_a", "read_b") for c in usage.get(k) or []]
    return {
        "calls": len(calls),
        "input_tokens": sum(int(c.get("input_tokens") or 0) for c in calls),
        "output_tokens": sum(int(c.get("output_tokens") or 0) for c in calls),
    }


@router.post(
    "/batches",
    response_model=BatchResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Upload PDFs for one project",
)
async def create_batch(
    session: SessionDep,
    payload: CurrentUserPayload,
    user_id: CurrentUserId,
    service: ServiceDep,
    project_id: uuid.UUID = Form(...),
    files: list[UploadFile] = File(...),
    _perm: None = Depends(RequirePermission("finance.create")),
) -> BatchResponse:
    await _check_project(service, project_id, user_id)
    batch = await service.create_batch(project_id, files, user_id, _is_admin(payload))
    await session.commit()
    schedule(batch.id)
    return await _batch_response(service, batch)


@router.get("/batches", response_model=BatchListResponse, summary="Open and recent uploads")
async def list_batches(
    user_id: CurrentUserId,
    service: ServiceDep,
    project_id: uuid.UUID | None = Query(default=None),
    mine: bool = Query(default=True),
    open_only: bool = Query(default=True, alias="open"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    _perm: None = Depends(RequirePermission("finance.read")),
) -> BatchListResponse:
    from app.dependencies import accessible_project_ids

    ids = await accessible_project_ids(service.session, user_id)
    if project_id is not None:
        await _check_project(service, project_id, user_id)
        ids = {project_id}
    rows, total = await service.repo.list_batches(
        project_ids=ids,
        created_by=uuid.UUID(user_id) if mine else None,
        statuses=["queued", "processing", "review", "failed"] if open_only else None,
        offset=offset,
        limit=limit,
    )
    names = await service.repo.project_names({b.project_id for b in rows})
    items = []
    for b in rows:
        reqs = await service.repo.batch_requests(b.id)
        items.append(
            BatchListItem(
                id=b.id,
                project_id=b.project_id,
                project_name=names.get(b.project_id, ""),
                status=b.status,
                stage=b.stage,
                progress=b.progress,
                file_names=[f.get("name", "") for f in b.files or []],
                requests=len([r for r in reqs if r.status != "cancelled"]),
                created_at=b.created_at,
            )
        )
    return BatchListResponse(items=items, total=total, offset=offset, limit=limit)


@router.get("/batches/{batch_id}", response_model=BatchResponse)
async def get_batch(
    batch_id: uuid.UUID,
    user_id: CurrentUserId,
    service: ServiceDep,
    _perm: None = Depends(RequirePermission("finance.read")),
) -> BatchResponse:
    batch = await _batch_for(service, batch_id, user_id)
    return await _batch_response(service, batch)


@router.post("/batches/{batch_id}/retry", response_model=BatchResponse)
async def retry_batch(
    batch_id: uuid.UUID,
    session: SessionDep,
    user_id: CurrentUserId,
    service: ServiceDep,
    _perm: None = Depends(RequirePermission("finance.update")),
) -> BatchResponse:
    service.require_enabled()
    batch = await _batch_for(service, batch_id, user_id, for_update=True)
    if batch.status != "failed":
        raise refuse(status.HTTP_409_CONFLICT, "not_failed", "Only a failed upload can be retried")
    available, reason = service.extraction_state()
    batch.status, batch.attempt, batch.error_code, batch.safe_error = "queued", 0, None, None
    if batch.stage in ("received", "rendered") and batch.extraction not in ("pending", "ok"):
        batch.extraction = "pending" if available else reason
    await session.commit()
    schedule(batch.id)
    return await _batch_response(service, batch)


@router.post("/batches/{batch_id}/cancel", response_model=BatchResponse)
async def cancel_batch(
    batch_id: uuid.UUID,
    user_id: CurrentUserId,
    service: ServiceDep,
    _perm: None = Depends(RequirePermission("finance.update")),
) -> BatchResponse:
    batch = await _batch_for(service, batch_id, user_id, for_update=True)
    requests = await service.repo.batch_requests(batch.id, for_update=True)
    if any(r.status == "issued" for r in requests):
        raise refuse(
            status.HTTP_409_CONFLICT, "batch_has_issued", "An upload with an issued request cannot be cancelled"
        )
    batch.status = "cancelled"
    for r in requests:
        r.status = "cancelled"
    await service.session.flush()
    return await _batch_response(service, batch)


@router.get("/batches/{batch_id}/pages/{page_id}/image")
async def page_image(
    batch_id: uuid.UUID,
    page_id: str,
    user_id: CurrentUserId,
    service: ServiceDep,
    kind: str = Query(default="preview", pattern="^(preview|thumb)$"),
    _perm: None = Depends(RequirePermission("finance.read")),
) -> Response:
    batch = await _batch_for(service, batch_id, user_id)
    page = next((p for p in batch.pages or [] if p["page_id"] == page_id), None)
    key = ((page or {}).get("images") or {}).get(kind)
    if not key:
        raise refuse(status.HTTP_404_NOT_FOUND, "not_found", "No image yet")
    data = await get_storage_backend().get(key)
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@router.post("/batches/{batch_id}/pages/{page_id}/assign", response_model=BatchResponse)
async def assign_page(
    batch_id: uuid.UUID,
    page_id: str,
    body: AssignPageBody,
    user_id: CurrentUserId,
    service: ServiceDep,
    _perm: None = Depends(RequirePermission("finance.update")),
) -> BatchResponse:
    batch = await _batch_for(service, batch_id, user_id, for_update=True)
    await service.assign_page(batch, page_id, body.request_id, body.state, body.reason, user_id)
    return await _batch_response(service, batch)


@router.post("/batches/{batch_id}/requests", response_model=RequestResponse, status_code=status.HTTP_201_CREATED)
async def add_request(
    batch_id: uuid.UUID,
    user_id: CurrentUserId,
    service: ServiceDep,
    _perm: None = Depends(RequirePermission("finance.update")),
) -> RequestResponse:
    batch = await _batch_for(service, batch_id, user_id, for_update=True)
    if batch.status not in ("review",):
        raise refuse(status.HTTP_409_CONFLICT, "batch_not_in_review", "Wait until the upload is ready for review")
    req = await service.add_manual_request(batch, user_id)
    return await _request_response(service, req)


@router.post("/batches/{batch_id}/export", response_model=ExportResponse)
async def export_batch(
    batch_id: uuid.UUID,
    session: SessionDep,
    user_id: CurrentUserId,
    service: ServiceDep,
    _perm: None = Depends(RequirePermission("finance.read")),
) -> ExportResponse:
    batch = await _batch_for(service, batch_id, user_id, for_update=True)
    requests = [r for r in await service.repo.batch_requests(batch.id) if r.status == "issued"]
    if not requests:
        raise refuse(status.HTTP_409_CONFLICT, "nothing_issued", "No request of this upload is issued yet")
    storage = get_storage_backend()
    stamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S")
    buffer = io.BytesIO()
    included = 0
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for r in requests:
            key = (r.outputs or {}).get("pdf", {}).get("key")
            if not key:
                continue
            name = _safe_name(f"{r.number_display or r.draft_reference} {r.supplier_name} {r.invoice_number}")
            zf.writestr(f"{name}.pdf", await storage.get(key))
            included += 1
    zip_key = keys.export(batch.project_id, batch.id, stamp, "zip")
    await storage.put(zip_key, buffer.getvalue())
    export: dict[str, Any] = {"zip_key": zip_key, "at": stamp, "requests": included}
    workbook_error = None
    revisions = [r.register_revision for r in requests if r.register_revision]
    if revisions:
        latest = await service.repo.latest_revision(batch.project_id, "copy")
        if latest is not None:
            export["workbook_key"] = latest.storage_key
            export["workbook_revision"] = latest.revision
    else:
        workbook_error = "no_register_rows"
    batch.export = export
    await session.flush()
    return ExportResponse(
        batch_id=batch.id,
        requests=included,
        zip_ready=included > 0,
        workbook_ready="workbook_key" in export,
        workbook_error=workbook_error,
    )


@router.get("/batches/{batch_id}/export/{kind}")
async def download_export(
    batch_id: uuid.UUID,
    kind: str,
    user_id: CurrentUserId,
    service: ServiceDep,
    _perm: None = Depends(RequirePermission("finance.read")),
) -> Response:
    batch = await _batch_for(service, batch_id, user_id)
    key = (batch.export or {}).get("zip_key" if kind == "zip" else "workbook_key")
    if not key:
        raise refuse(status.HTTP_404_NOT_FOUND, "not_found", "Export first")
    data = await get_storage_backend().get(key)
    if kind == "zip":
        return _file(data, f"iskania-{batch.id.hex[:8]}.zip", "application/zip")
    return _file(
        data, "testovo-kopie-na-registara.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )


# ── Requests ─────────────────────────────────────────────────────────────────


async def _request_response(service: IskaniaService, req: IskaniaRequest) -> RequestResponse:
    names = await service.repo.project_names({req.project_id})
    outputs = {
        k: OutputState(**{f: v.get(f) for f in ("status", "error", "error_code", "at", "label")})
        for k, v in (req.outputs or {}).items()
    }
    return RequestResponse(
        id=req.id,
        project_id=req.project_id,
        project_name=names.get(req.project_id, ""),
        batch_id=req.batch_id,
        profile_version=req.profile_version,
        packet_index=req.packet_index,
        status=req.status,
        review_flags=list(req.review_flags or []),
        series=req.series,
        number=req.number,
        number_display=req.number_display,
        draft_reference=req.draft_reference,
        supplier_name=req.supplier_name,
        supplier_eik=req.supplier_eik,
        invoice_number=req.invoice_number,
        invoice_date=req.invoice_date,
        currency=req.currency,
        payable=req.payable,
        fields=req.fields or {},
        disagreements=req.disagreements or [],
        blockers=open_blockers(req.disagreements or []) if req.status != "issued" else [],
        corrections=list(req.corrections or [])[-100:],
        pages=list(req.pages or []),
        notes=req.notes,
        row_version=req.row_version,
        issue_version=req.issue_version,
        issued_at=req.issued_at,
        issued_by=req.issued_by,
        outputs=outputs,
        signed_covers=[{k: v for k, v in c.items() if k != "key"} for c in req.signed_covers or []],
        register_row=req.register_row,
        register_revision=req.register_revision,
        register_mode=(req.frozen or {}).get("register_mode") or get_settings().iskania_register_mode,
        created_by=req.created_by,
        created_at=req.created_at,
        updated_at=req.updated_at,
    )


@router.get("/requests", response_model=RegisterListResponse, summary="Register of payment requests")
async def list_requests(
    user_id: CurrentUserId,
    service: ServiceDep,
    project_id: uuid.UUID | None = Query(default=None),
    supplier: str | None = Query(default=None, max_length=200),
    status_filter: str | None = Query(default=None, alias="status", max_length=20),
    number: str | None = Query(default=None, max_length=60),
    date_from: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    date_to: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=500),
    _perm: None = Depends(RequirePermission("finance.read")),
) -> RegisterListResponse:
    from app.dependencies import accessible_project_ids

    ids = await accessible_project_ids(service.session, user_id)
    if project_id is not None:
        await _check_project(service, project_id, user_id)
    rows, total = await service.repo.list_requests(
        project_ids=ids,
        project_id=project_id,
        supplier=supplier,
        status=status_filter,
        number=number,
        date_from=date_from,
        date_to=date_to,
        offset=offset,
        limit=limit,
    )
    names = await service.repo.project_names({r.project_id for r in rows})
    users = await service.repo.user_names({r.created_by for r in rows if r.created_by})
    return RegisterListResponse(
        items=[
            RegisterItem(
                id=r.id,
                project_id=r.project_id,
                project_name=names.get(r.project_id, ""),
                number_display=r.number_display,
                draft_reference=r.draft_reference,
                invoice_number=r.invoice_number,
                invoice_date=r.invoice_date,
                supplier_name=r.supplier_name,
                payable=r.payable,
                currency=r.currency,
                status=r.status,
                issued_at=r.issued_at,
                created_at=r.created_at,
                created_by=r.created_by,
                created_by_name=users.get(r.created_by, "") if r.created_by else "",
                has_pdf=(r.outputs or {}).get("pdf", {}).get("status") == "done",
                has_excel=(r.outputs or {}).get("excel", {}).get("status") == "done",
            )
            for r in rows
        ],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.get("/requests/{request_id}", response_model=RequestResponse)
async def get_request(
    request_id: uuid.UUID,
    user_id: CurrentUserId,
    service: ServiceDep,
    _perm: None = Depends(RequirePermission("finance.read")),
) -> RequestResponse:
    req = await _request_for(service, request_id, user_id)
    return await _request_response(service, req)


@router.patch("/requests/{request_id}", response_model=RequestResponse)
async def update_request(
    request_id: uuid.UUID,
    body: RequestUpdate,
    user_id: CurrentUserId,
    service: ServiceDep,
    _perm: None = Depends(RequirePermission("finance.update")),
) -> RequestResponse:
    req = await _request_for(service, request_id, user_id, for_update=True)
    req = await service.update_request(req, body, user_id)
    return await _request_response(service, req)


@router.post("/requests/{request_id}/confirm", response_model=RequestResponse, summary="Issue a request, once")
async def confirm_request(
    request_id: uuid.UUID,
    body: ConfirmBody,
    session: SessionDep,
    payload: CurrentUserPayload,
    user_id: CurrentUserId,
    service: ServiceDep,
    _perm: None = Depends(RequirePermission("iskania.issue")),
) -> RequestResponse:
    await _request_for(service, request_id, user_id)
    req, _issued_now = await service.confirm(request_id, body, user_id, _is_admin(payload))
    await session.commit()
    await run_pending_outputs(req.id, app_name=get_settings().app_name, user_id=uuid.UUID(user_id))
    await session.refresh(req)
    return await _request_response(service, req)


@router.post("/requests/{request_id}/outputs/retry", response_model=RequestResponse)
async def retry_outputs(
    request_id: uuid.UUID,
    session: SessionDep,
    user_id: CurrentUserId,
    service: ServiceDep,
    _perm: None = Depends(RequirePermission("iskania.issue")),
) -> RequestResponse:
    req = await _request_for(service, request_id, user_id)
    if req.status != "issued":
        raise refuse(status.HTTP_409_CONFLICT, "not_issued", "Only an issued request has outputs")
    await session.commit()
    await run_pending_outputs(req.id, app_name=get_settings().app_name, user_id=uuid.UUID(user_id))
    await session.refresh(req)
    return await _request_response(service, req)


@router.post(
    "/requests/{request_id}/publish", response_model=RequestResponse, summary="Publish to the official register"
)
async def publish_request(
    request_id: uuid.UUID,
    session: SessionDep,
    user_id: CurrentUserId,
    service: ServiceDep,
    _perm: None = Depends(RequirePermission("iskania.publish")),
) -> RequestResponse:
    """A manager's explicit step in live mode: write the row into the official register."""
    req = await _request_for(service, request_id, user_id, for_update=True)
    publish = (req.outputs or {}).get("publish") or {}
    if req.status != "issued" or publish.get("status") not in ("awaiting", "failed", "blocked"):
        raise refuse(status.HTTP_409_CONFLICT, "not_publishable", "This request is not waiting for publication")
    outputs = dict(req.outputs or {})
    outputs["publish"] = {
        **publish,
        "status": "pending",
        "approved_by": user_id,
        "approved_at": datetime.now(UTC).isoformat(),
    }
    req.outputs = outputs
    await session.commit()
    await run_pending_outputs(req.id, app_name=get_settings().app_name, user_id=uuid.UUID(user_id))
    await session.refresh(req)
    return await _request_response(service, req)


@router.post("/requests/{request_id}/reopen", response_model=RequestResponse)
async def reopen_request(
    request_id: uuid.UUID,
    user_id: CurrentUserId,
    service: ServiceDep,
    _perm: None = Depends(RequirePermission("iskania.issue")),
) -> RequestResponse:
    req = await _request_for(service, request_id, user_id, for_update=True)
    req = await service.reopen(req, user_id)
    profile = await service.repo.profile_version(req.project_id, req.profile_version)
    await service.refresh(req, profile)
    return await _request_response(service, req)


@router.get("/requests/{request_id}/files/{kind}")
async def download_request_file(
    request_id: uuid.UUID,
    kind: str,
    user_id: CurrentUserId,
    service: ServiceDep,
    _perm: None = Depends(RequirePermission("finance.read")),
) -> Response:
    req = await _request_for(service, request_id, user_id)
    storage = get_storage_backend()
    name = _safe_name(f"{req.number_display or req.draft_reference} {req.supplier_name} {req.invoice_number}")
    outputs = req.outputs or {}
    if kind in ("pdf", "cover"):
        key = (outputs.get(kind) or {}).get("key")
        if not key:
            raise refuse(status.HTTP_404_NOT_FOUND, "not_found", "Not generated yet")
        suffix = "" if kind == "pdf" else " - zaglavna"
        return _file(await storage.get(key), f"{name}{suffix}.pdf", "application/pdf", inline=True)
    if kind == "xlsx":
        if not req.register_revision:
            raise refuse(status.HTTP_404_NOT_FOUND, "not_found", "No register copy yet")
        revision = await service.repo.revision(req.project_id, req.register_revision)
        if revision is None:
            raise refuse(status.HTTP_404_NOT_FOUND, "not_found", "No register copy yet")
        label = "testovo-kopie-na-registara" if revision.mode == "copy" else "registar"
        return _file(
            await storage.get(revision.storage_key),
            f"{label}-r{revision.revision}.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    raise refuse(status.HTTP_404_NOT_FOUND, "not_found", "Unknown file kind")


@router.post("/requests/{request_id}/signed-cover")
async def upload_signed_cover(
    request_id: uuid.UUID,
    user_id: CurrentUserId,
    service: ServiceDep,
    file: UploadFile = File(...),
    _perm: None = Depends(RequirePermission("finance.update")),
) -> dict[str, Any]:
    req = await _request_for(service, request_id, user_id, for_update=True)
    data = await _read_upload(file, MAX_IMAGE_BYTES)
    entry = await service.upload_signed_cover(req, data, file.filename or "signed.pdf", user_id)
    return {k: v for k, v in entry.items() if k != "key"}


@router.post("/requests/{request_id}/signed-cover/{cover_id}/accept", response_model=RequestResponse)
async def accept_signed_cover(
    request_id: uuid.UUID,
    cover_id: str,
    body: SignedCoverAccept,
    user_id: CurrentUserId,
    service: ServiceDep,
    _perm: None = Depends(RequirePermission("iskania.issue")),
) -> RequestResponse:
    req = await _request_for(service, request_id, user_id, for_update=True)
    await service.accept_signed_cover(req, cover_id, body.confirm_match, user_id)
    return await _request_response(service, req)
