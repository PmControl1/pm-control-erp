"""What a confirmed request produces: the packet PDF, the register row, and publication.

Each output has its own state on the request (``pending``, ``done``,
``failed``, ``blocked``, ``disabled``), is produced in its own transaction, and
can be retried on its own. A failed register write after a successful PDF is
retried without reading anything again and without a second number, because
everything here is built from the frozen record.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.storage import get_storage_backend
from app.modules.iskania import keys
from app.modules.iskania.assembly import AssemblyError, SourcePage, assemble
from app.modules.iskania.cover import CoverAttachment, CoverData, format_money, render_cover
from app.modules.iskania.models import IskaniaRegisterRevision, IskaniaRequest
from app.modules.iskania.publisher import PublishError, backup_path, publisher_from_settings
from app.modules.iskania.repository import IskaniaRepository
from app.modules.iskania.workbook import WorkbookError, fill_request, find_number_row

logger = logging.getLogger(__name__)

TEST_MARK = "ТЕСТОВО КОПИЕ"
COPY_LABEL = "Тестово копие на регистъра"


def _now() -> str:
    return datetime.now(UTC).isoformat()


def initial_outputs(register_mode: str, has_template: bool, mapping_verified: bool) -> dict[str, Any]:
    """Output states right after confirmation."""
    outputs: dict[str, Any] = {"pdf": {"status": "pending"}, "cover": {"status": "pending"}}
    if register_mode == "copy":
        if not has_template:
            outputs["excel"] = {"status": "blocked", "error_code": "no_template", "label": COPY_LABEL}
        elif not mapping_verified:
            outputs["excel"] = {"status": "blocked", "error_code": "mapping_not_verified", "label": COPY_LABEL}
        else:
            outputs["excel"] = {"status": "pending", "label": COPY_LABEL}
        outputs["publish"] = {"status": "disabled"}
    else:
        # Live publication waits for a manager's explicit action.
        outputs["excel"] = {"status": "disabled"}
        outputs["publish"] = {"status": "awaiting"}
    return outputs


def amount_of(fields: dict[str, Any], name: str) -> Decimal | None:
    f = fields.get(name) or {}
    if f.get("state") == "known" and f.get("value") not in (None, ""):
        return Decimal(str(f["value"]))
    if f.get("state") == "absent":
        return Decimal("0")
    return None


def cover_data(frozen: dict[str, Any], *, app_name: str, logo_png: bytes | None = None) -> CoverData:
    """Everything the cover shows, taken from the frozen record only."""
    fields = frozen.get("fields") or {}
    profile = frozen.get("profile") or {}

    def text(name: str) -> str:
        return str((fields.get(name) or {}).get("value") or "")

    amounts: list[tuple[str, Decimal | None, bool]] = []
    work_gross, discount = amount_of(fields, "work_gross"), amount_of(fields, "discount")
    if discount:
        amounts.append(("Стойност на работите преди отстъпка", work_gross, False))
        amounts.append(("Отстъпка", -discount, False))
    amounts.append(("Стойност на работите", amount_of(fields, "work_amount_effective"), False))
    advance = amount_of(fields, "advance_applied")
    if advance:
        amounts.append(("Приспаднат аванс", -advance, False))
    rate = str((fields.get("vat_rate") or {}).get("value") or "20")
    amounts += [
        ("Данъчна основа", amount_of(fields, "tax_base"), False),
        (f"ДДС {rate.rstrip('0').rstrip('.') if '.' in rate else rate}%", amount_of(fields, "vat_amount"), False),
        ("Сума по фактура", amount_of(fields, "invoice_gross"), False),
    ]
    retention = amount_of(fields, "retention")
    if retention:
        amounts.append(("Задържана гаранция", -retention, False))
    for adj in fields.get("adjustments") or []:
        amounts.append((str(adj.get("label") or "Корекция"), Decimal(str(adj.get("amount"))), False))
    amounts.append(("ОБЩО ЗА ПЛАЩАНЕ", amount_of(fields, "payable"), True))

    attachments = [
        CoverAttachment(
            doc_type=str(p.get("doc_type") or "unknown"),
            file_name=str(p.get("file_name") or ""),
            source_page=int(p.get("page_index") or 0),
            output_page=i + 2,
        )
        for i, p in enumerate(frozen.get("pages") or [])
    ]
    budget = text("budget_article")
    activity = next((b.get("activity", "") for b in profile.get("budget_codes") or [] if b.get("code") == budget), "")
    payment_code = text("payment_type")
    payment_label = next(
        (t.get("label") or t.get("code") for t in profile.get("payment_types") or [] if t.get("code") == payment_code),
        payment_code,
    )
    footer = f"{app_name} · издание {frozen.get('issue_version')} · " + (
        "тестово копие, не е официален документ" if frozen.get("test") else "официално искане"
    )
    return CoverData(
        title=str((profile.get("documents") or {}).get("title") or "ИСКАНЕ ЗА ПЛАЩАНЕ"),
        number_display=str(frozen.get("number_display") or frozen.get("draft_reference") or ""),
        date=str(frozen.get("issued_at") or "")[:10],
        project_name=str(profile.get("display_name") or frozen.get("project_name") or ""),
        subproject=text("subproject"),
        client_name=text("client_name"),
        client_eik=text("client_eik"),
        supplier_name=text("supplier_name"),
        supplier_eik=text("supplier_eik"),
        invoice_number=text("invoice_number"),
        invoice_date=text("invoice_date"),
        service_date=text("service_date"),
        act_numbers=text("act_numbers"),
        description=text("description"),
        budget_article=budget,
        budget_activity=str(activity),
        payment_type=str(payment_label),
        requester=text("requester"),
        currency=text("currency") or "EUR",
        amounts=amounts,
        attachments=attachments,
        approvers=[dict(a) for a in profile.get("approvers") or []],
        verification_code=str(frozen.get("verification_code") or ""),
        footer=footer,
        test_mark=TEST_MARK if frozen.get("test") else "",
        logo_png=logo_png,
    )


async def produce_pdf(session: AsyncSession, req: IskaniaRequest, *, app_name: str) -> None:
    """Render the cover, merge the original pages, verify, store. Updates ``outputs``."""
    storage = get_storage_backend()
    frozen = req.frozen
    logo = None
    if frozen.get("logo_key"):
        try:
            logo = await storage.get(frozen["logo_key"])
        except Exception:  # noqa: BLE001 - a missing logo never blocks the request
            logo = None
    data = cover_data(frozen, app_name=app_name, logo_png=logo)
    cover_pdf = render_cover(data)

    originals: dict[str, bytes] = {}
    sources: list[SourcePage] = []
    for p in frozen.get("pages") or []:
        key = str(p["file_key"])
        if key not in originals:
            originals[key] = await storage.get(key)
        sources.append(
            SourcePage(
                file_key=key,
                page_index=int(p["page_index"]) - 1,
                rotation=int(p.get("rotation") or 0),
                page_id=str(p["page_id"]),
            )
        )
    payable = amount_of(frozen.get("fields") or {}, "payable")
    packet, manifest = assemble(
        cover_pdf,
        sources,
        originals,
        manifest_extra={
            "title": f"{data.title} {data.number_display}",
            "cover_must_contain": [data.number_display, format_money(payable)],
        },
    )
    version = int(frozen.get("issue_version") or 1)
    packet_key = keys.packet(req.project_id, req.id, version)
    cover_key = keys.cover(req.project_id, req.id, version)
    await storage.put(packet_key, packet)
    await storage.put(cover_key, cover_pdf)
    outputs = dict(req.outputs or {})
    outputs["pdf"] = {
        "status": "done",
        "key": packet_key,
        "sha256": hashlib.sha256(packet).hexdigest(),
        "pages": manifest["pages"],
        "at": _now(),
        "signed": False,
    }
    outputs["cover"] = {"status": "done", "key": cover_key, "at": _now()}
    req.outputs = outputs


async def produce_register_copy(session: AsyncSession, req: IskaniaRequest, *, user_id: uuid.UUID | None) -> None:
    """Append (or, for a re-issue, update) this request's row in the project's register copy.

    Runs under a per-project advisory lock, so one publisher writes one
    workbook at a time. If the latest revision already holds this request at
    this issue version, nothing is written again.
    """
    repo = IskaniaRepository(session)
    storage = get_storage_backend()
    register = (req.frozen or {}).get("register") or {}
    template_key, template_sha = register.get("template_key"), register.get("template_sha256")
    register_cfg = register.get("config") or {}
    if not template_key:
        raise WorkbookError("no_template", "The project has no register template")
    await repo.lock_project(req.project_id, "register")
    latest = await repo.latest_revision(req.project_id, "copy")
    version = int(req.frozen.get("issue_version") or 1)
    if latest is not None and (latest.published or {}).get("template_sha256") == template_sha:
        for row in latest.rows or []:
            if row.get("request_id") == str(req.id) and int(row.get("issue_version") or 0) == version:
                _excel_done(req, latest.revision, int(row["row"]))
                return
        base_bytes = await storage.get(latest.storage_key)
        base_rows = list(latest.rows or [])
        base_revision = latest.revision
    else:
        base_bytes = await storage.get(template_key)
        base_rows, base_revision = [], None

    target_row = None
    for row in base_rows:
        if row.get("request_id") == str(req.id):
            target_row = int(row["row"])
    record = {
        "fields": req.frozen.get("fields") or {},
        "number_display": req.frozen.get("number_display"),
        "draft_reference": req.draft_reference,
    }
    new_bytes, used_row = fill_request(base_bytes, register_cfg, record, row=target_row)
    revision_no = await repo.next_revision_number(req.project_id)
    key = keys.register(req.project_id, revision_no)
    await storage.put(key, new_bytes)
    rows = [r for r in base_rows if r.get("request_id") != str(req.id)]
    rows.append(
        {
            "request_id": str(req.id),
            "row": used_row,
            "issue_version": version,
            "number": req.frozen.get("number_display"),
        }
    )
    session.add(
        IskaniaRegisterRevision(
            project_id=req.project_id,
            revision=revision_no,
            base_revision=base_revision,
            mode="copy",
            profile_version=int(register.get("profile_version") or req.profile_version),
            storage_key=key,
            sha256=hashlib.sha256(new_bytes).hexdigest(),
            rows=rows,
            published={"template_sha256": template_sha},
            created_by=user_id,
            note=f"request {req.frozen.get('number_display') or req.draft_reference}",
        )
    )
    await session.flush()
    _excel_done(req, revision_no, used_row)


def _excel_done(req: IskaniaRequest, revision: int, row: int) -> None:
    outputs = dict(req.outputs or {})
    outputs["excel"] = {"status": "done", "revision": revision, "row": row, "at": _now(), "label": COPY_LABEL}
    req.outputs = outputs
    req.register_revision = revision
    req.register_row = row


def mark_failed(req: IskaniaRequest, kind: str, exc: Exception) -> None:
    outputs = dict(req.outputs or {})
    entry = dict(outputs.get(kind) or {})
    if isinstance(exc, WorkbookError):
        code, message = exc.code, str(exc)
        entry["params"] = exc.params
    elif isinstance(exc, PublishError):
        code, message = exc.code, str(exc)
    elif isinstance(exc, AssemblyError):
        code, message = "assembly_failed", "; ".join(exc.problems[:3])
    else:
        code, message = "output_failed", type(exc).__name__
    entry.update({"status": "failed", "error_code": code, "error": message, "at": _now()})
    outputs[kind] = entry
    req.outputs = outputs


async def run_pending_outputs(
    request_id: uuid.UUID,
    *,
    app_name: str,
    user_id: uuid.UUID | None,
    session_factory: Any = None,
) -> None:
    """Produce every output of an issued request that is pending or failed, each on its own.

    One transaction per output, and inside it a savepoint around the work, so
    a failure rolls back only that output's partial work and is recorded on
    the request while the other outputs keep their results.
    """
    if session_factory is None:
        from app.database import async_session_factory as session_factory

    for kind in ("pdf", "excel", "publish"):
        async with session_factory() as session:
            repo = IskaniaRepository(session)
            req = await repo.get_request(request_id, for_update=True)
            if req is None or req.status != "issued":
                await session.rollback()
                return
            state = ((req.outputs or {}).get(kind) or {}).get("status")
            if state not in ("pending", "failed"):
                await session.rollback()
                continue
            try:
                async with session.begin_nested():
                    if kind == "pdf":
                        await produce_pdf(session, req, app_name=app_name)
                    elif kind == "excel":
                        await produce_register_copy(session, req, user_id=user_id)
                    else:
                        await produce_publication(session, req, user_id=user_id)
            except Exception as exc:  # noqa: BLE001 - recorded on the request, never lost
                logger.warning("iskania output %s failed for request %s: %s", kind, request_id, type(exc).__name__)
                await session.refresh(req)
                mark_failed(req, kind, exc)
            await session.commit()


def _publish_blocked(req: IskaniaRequest, code: str, message: str) -> None:
    outputs = dict(req.outputs or {})
    outputs["publish"] = {"status": "blocked", "error_code": code, "error": message, "at": _now()}
    req.outputs = outputs


async def produce_publication(
    session: AsyncSession, req: IskaniaRequest, *, user_id: uuid.UUID | None, publisher: Any = None
) -> None:
    """Write this request's row into the official register, against the exact revision read.

    See :mod:`publisher` for the order of operations. Runs under the same
    per-project lock as the register copy, so one publisher writes one
    workbook at a time from this application.
    """
    from app.config import get_settings

    register = (req.frozen or {}).get("register") or {}
    cfg = register.get("config") or {}
    path = str(cfg.get("publish_path") or "")
    if (req.frozen or {}).get("register_mode") != "live" or not cfg.get("live_approved") or not path:
        _publish_blocked(req, "live_not_approved", "Live publication is not approved for this project")
        return
    publisher = publisher or publisher_from_settings(get_settings())
    if publisher is None:
        _publish_blocked(req, "publisher_not_configured", "No publisher is configured for the official register")
        return

    repo = IskaniaRepository(session)
    await repo.lock_project(req.project_id, "register")
    number = str(req.frozen.get("number_display") or "")
    downloaded = await publisher.download(path)
    existing_row = find_number_row(downloaded.data, cfg, number)
    version = int(req.frozen.get("issue_version") or 1)
    record = {
        "fields": req.frozen.get("fields") or {},
        "number_display": number,
        "draft_reference": req.draft_reference,
    }
    backup = None
    if existing_row is not None and version == 1:
        # Already published (the upload went through and the record of it did
        # not). Never a second row.
        new_bytes, used_row, new_rev = downloaded.data, existing_row, downloaded.rev
    else:
        new_bytes, used_row = fill_request(downloaded.data, cfg, record, row=existing_row)
        backup = backup_path(path, downloaded.rev)
        await publisher.upload(backup, downloaded.data, replace_rev=None)
        new_rev = await publisher.upload(path, new_bytes, replace_rev=downloaded.rev)

    storage = get_storage_backend()
    revision_no = await repo.next_revision_number(req.project_id)
    key = keys.register(req.project_id, revision_no)
    await storage.put(key, new_bytes)
    session.add(
        IskaniaRegisterRevision(
            project_id=req.project_id,
            revision=revision_no,
            mode="live",
            profile_version=int(register.get("profile_version") or req.profile_version),
            storage_key=key,
            sha256=hashlib.sha256(new_bytes).hexdigest(),
            rows=[{"request_id": str(req.id), "row": used_row, "issue_version": version, "number": number}],
            published={"path": path, "rev_before": downloaded.rev, "rev_after": new_rev, "backup": backup},
            created_by=user_id,
            note=f"published {number}",
        )
    )
    await session.flush()
    outputs = dict(req.outputs or {})
    outputs["publish"] = {"status": "done", "revision": revision_no, "row": used_row, "rev": new_rev, "at": _now()}
    req.outputs = outputs
    req.register_revision = revision_no
    req.register_row = used_row
