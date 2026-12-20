"""What a confirmed request produces: one PDF, the cover followed by the original pages.

The output has its own state on the request (``pending``, ``done``,
``failed``), is produced in its own transaction, and can be retried on its
own: a retry reads nothing again and gives no second number, because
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
from app.modules.iskania.models import IskaniaRequest
from app.modules.iskania.repository import IskaniaRepository

logger = logging.getLogger(__name__)

#: Signature boxes of a cover whose project names no approvers: the requester
#: prepares it, the other two are signed by hand.
DEFAULT_APPROVERS = ("prepared", "checked", "approved")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def initial_outputs() -> dict[str, Any]:
    """Output states right after confirmation."""
    return {"pdf": {"status": "pending"}, "cover": {"status": "pending"}}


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
    footer = f"{app_name} · издание {frozen.get('issue_version')}"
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
        approvers=[dict(a) for a in profile.get("approvers") or []]
        or [{"role": role, "name": text("requester") if role == "prepared" else ""} for role in DEFAULT_APPROVERS],
        verification_code=str(frozen.get("verification_code") or ""),
        footer=footer,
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


def mark_failed(req: IskaniaRequest, kind: str, exc: Exception) -> None:
    outputs = dict(req.outputs or {})
    entry = dict(outputs.get(kind) or {})
    if isinstance(exc, AssemblyError):
        code, message = "assembly_failed", "; ".join(exc.problems[:3])
    else:
        code, message = "output_failed", type(exc).__name__
    entry.update({"status": "failed", "error_code": code, "error": message, "at": _now()})
    outputs[kind] = entry
    req.outputs = outputs


async def run_pending_outputs(request_id: uuid.UUID, *, app_name: str, session_factory: Any = None) -> None:
    """Produce the PDF of an issued request if it is pending or failed.

    One transaction, and inside it a savepoint around the work, so a failure
    rolls back only the partial work and is recorded on the request.
    """
    if session_factory is None:
        from app.database import async_session_factory as session_factory

    async with session_factory() as session:
        repo = IskaniaRepository(session)
        req = await repo.get_request(request_id, for_update=True)
        if req is None or req.status != "issued":
            await session.rollback()
            return
        state = ((req.outputs or {}).get("pdf") or {}).get("status")
        if state not in ("pending", "failed"):
            await session.rollback()
            return
        try:
            async with session.begin_nested():
                await produce_pdf(session, req, app_name=app_name)
        except Exception as exc:  # noqa: BLE001 - recorded on the request, never lost
            logger.warning("iskania output pdf failed for request %s: %s", request_id, type(exc).__name__)
            await session.refresh(req)
            mark_failed(req, "pdf", exc)
        await session.commit()
