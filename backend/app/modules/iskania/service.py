"""Business rules of the payment-request module: uploads, review, confirmation.

The router authenticates and checks permissions; everything that decides what
a person may do with a project, a batch or a request is here, so the rules do
not depend on which endpoint was called.
"""

from __future__ import annotations

import copy
import hashlib
import logging
import re
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from fastapi import UploadFile, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.core.storage import get_storage_backend
from app.core.upload_streaming import stream_upload_to_temp
from app.dependencies import accessible_project_ids, verify_project_access
from app.modules.iskania import keys
from app.modules.iskania.anthropic_reader import reader_from_settings
from app.modules.iskania.assembly import image_to_pdf_page
from app.modules.iskania.cover import format_money, verification_code
from app.modules.iskania.errors import refuse
from app.modules.iskania.models import IskaniaBatch, IskaniaProfile, IskaniaRequest
from app.modules.iskania.money import parse_amount_text
from app.modules.iskania.outputs import initial_outputs
from app.modules.iskania.pages import PdfRejected, inspect_pdf, page_id
from app.modules.iskania.reconcile import (
    COMPUTED,
    EDITABLE_MONEY,
    TEXT_FIELDS,
    empty_fields,
    open_blockers,
    recompute,
    resolution,
    with_requester,
)
from app.modules.iskania.repository import IskaniaRepository
from app.modules.iskania.schemas import (
    ConfirmBody,
    ProfileConfig,
    RequestUpdate,
)

logger = logging.getLogger(__name__)

OPEN_BATCH_STATUSES = ["queued", "processing", "review", "failed"]
_DATE_DMY = re.compile(r"^(\d{1,2})[./-](\d{1,2})[./-](\d{4})$")


def _now() -> datetime:
    return datetime.now(UTC)


def _uuid(value: str | uuid.UUID | None) -> uuid.UUID | None:
    if value is None:
        return None
    try:
        return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
    except ValueError:
        return None


class IskaniaService:
    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self.repo = IskaniaRepository(session)

    # ── Status and access ────────────────────────────────────────────────

    def extraction_state(self) -> tuple[bool, str]:
        s = self.settings
        if not s.iskania_enabled:
            return False, "module_disabled"
        key = s.iskania_anthropic_api_key.get_secret_value() if s.iskania_anthropic_api_key else ""
        if not key:
            return False, "no_key"
        if not s.iskania_allow_external_processing:
            return False, "external_processing_off"
        return True, ""

    def require_enabled(self) -> None:
        if not self.settings.iskania_enabled:
            raise refuse(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "module_disabled",
                "Payment requests are switched off on this server",
            )

    async def require_project(self, project_id: uuid.UUID, user_id: str) -> None:
        await verify_project_access(project_id, user_id, self.session)

    async def profile_for_work(self, project_id: uuid.UUID) -> IskaniaProfile:
        """The profile an upload or a confirmation runs under.

        Every project the caller can open works without any setup: the first
        upload stores a profile with the defaults, so a request still records
        the configuration it was read and issued under.
        """
        profile = await self.repo.current_profile(project_id)
        if profile is not None:
            return profile
        await self.repo.lock_project(project_id, "profile")
        profile = await self.repo.current_profile(project_id)
        if profile is not None:
            return profile
        return await self.repo.new_profile_version(
            None,
            project_id,
            enabled=True,
            config=ProfileConfig().model_dump(mode="json", by_alias=True),
        )

    # ── Projects ─────────────────────────────────────────────────────────

    async def list_projects(self, user_id: str) -> list[tuple[uuid.UUID, str]]:
        """Every live project the caller can open, by name."""
        ids = await accessible_project_ids(self.session, user_id, live_only=True) or set()
        names = await self.repo.project_names(ids)
        return sorted(names.items(), key=lambda item: item[1].casefold())

    # ── Batches ──────────────────────────────────────────────────────────

    async def create_batch(self, project_id: uuid.UUID, files: list[UploadFile], user_id: str) -> IskaniaBatch:
        """Store the uploaded documents for one project and queue them for reading.

        PDFs are kept as uploaded. A photo or scan (JPEG, PNG, ...) becomes a
        one-page PDF on arrival, so everything after this treats pages alike.
        """
        self.require_enabled()
        profile = await self.profile_for_work(project_id)
        s = self.settings
        if not files:
            raise refuse(status.HTTP_400_BAD_REQUEST, "no_files", "Choose at least one document")
        if len(files) > s.iskania_max_files:
            raise refuse(status.HTTP_413_CONTENT_TOO_LARGE, "too_many_files", "Too many files", max=s.iskania_max_files)

        max_bytes = s.iskania_max_file_mb * 1024 * 1024
        received: list[dict[str, Any]] = []
        total_pages = 0
        for index, upload in enumerate(files, start=1):
            name = (upload.filename or f"file-{index}.pdf").strip()[:255]
            try:
                async with stream_upload_to_temp(upload, max_bytes=max_bytes) as up:
                    data = up.path.read_bytes()
                    sha = up.sha256_hex
            except ValueError as exc:
                raise refuse(
                    status.HTTP_413_CONTENT_TOO_LARGE,
                    "file_too_large",
                    "A file is too large",
                    file=name,
                    max_mb=s.iskania_max_file_mb,
                ) from exc
            if not data:
                raise refuse(status.HTTP_400_BAD_REQUEST, "file_empty", "A file is empty", file=name)
            if not _looks_like_pdf(data):
                # The fingerprint stays the uploaded photo's, so the same
                # photo uploaded twice is still recognised.
                data, name = _photo_as_pdf(data, name)
            try:
                info = inspect_pdf(data)
            except PdfRejected as exc:
                raise refuse(status.HTTP_422_UNPROCESSABLE_CONTENT, f"pdf_{exc.code}", str(exc), file=name) from exc
            total_pages += info.page_count
            if total_pages > s.iskania_max_pages:
                raise refuse(
                    status.HTTP_413_CONTENT_TOO_LARGE, "too_many_pages", "Too many pages", max=s.iskania_max_pages
                )
            received.append(
                {"index": index, "name": name, "sha256": sha, "data": data, "info": info, "size": len(data)}
            )

        fingerprint = hashlib.sha256("|".join(sorted(f["sha256"] for f in received)).encode()).hexdigest()
        existing = await self.repo.find_batch_by_fingerprint(project_id, fingerprint)
        if existing is not None:
            raise refuse(
                status.HTTP_409_CONFLICT, "duplicate_upload", "These files were already uploaded", batch_id=existing.id
            )

        warnings: list[dict[str, Any]] = []
        recent, _ = await self.repo.list_batches(
            project_ids={project_id}, created_by=None, statuses=None, offset=0, limit=200
        )
        seen = {f.get("sha256"): b.id for b in recent if b.status != "cancelled" for f in b.files or []}
        for f in received:
            if f["sha256"] in seen:
                warnings.append(
                    {"code": "file_seen_before", "params": {"file": f["name"], "batch_id": str(seen[f["sha256"]])}}
                )

        batch_id = uuid.uuid4()
        storage = get_storage_backend()
        files_meta: list[dict[str, Any]] = []
        pages_meta: list[dict[str, Any]] = []
        order = 0
        for f in received:
            key = keys.original(project_id, batch_id, f["index"])
            await storage.put(key, f["data"])
            files_meta.append(
                {
                    "file_index": f["index"],
                    "name": f["name"],
                    "sha256": f["sha256"],
                    "page_count": f["info"].page_count,
                    "size": f["size"],
                    "key": key,
                }
            )
            for p_index in range(1, f["info"].page_count + 1):
                width, height = f["info"].sizes[p_index - 1]
                pages_meta.append(
                    {
                        "page_id": page_id(f["index"], p_index),
                        "file_index": f["index"],
                        "page_index": p_index,
                        "file_name": f["name"],
                        "file_key": key,
                        "order": order,
                        "width": width,
                        "height": height,
                        "text_chars": f["info"].text_chars[p_index - 1],
                        "doc_type": "",
                        "rotation_suggested": 0,
                        "request_id": None,
                        "state": "held",
                        "reason": "not_processed",
                        "candidates": [],
                        "images": {},
                    }
                )
                order += 1

        available, reason = self.extraction_state()
        batch = IskaniaBatch(
            id=batch_id,
            project_id=project_id,
            profile_version=profile.version,
            created_by=_uuid(user_id),
            status="queued",
            stage="received",
            upload_fingerprint=fingerprint,
            files=files_meta,
            pages=pages_meta,
            warnings=warnings,
            extraction="pending" if available else reason,
            model=self.settings.iskania_model if available else None,
        )
        self.session.add(batch)
        await self.session.flush()
        return batch

    async def get_request_checked(
        self, request_id: uuid.UUID, user_id: str, *, for_update: bool = False
    ) -> IskaniaRequest:
        req = await self.repo.get_request(request_id, for_update=for_update)
        if req is None:
            raise refuse(status.HTTP_404_NOT_FOUND, "not_found", "Not found")
        await self.require_project(req.project_id, user_id)
        return req

    async def assign_page(
        self, batch: IskaniaBatch, pid: str, target: uuid.UUID | None, state: str, reason: str, user_id: str
    ) -> None:
        """Move a page to a request, or back to the batch's held pages. Every page stays accounted for."""
        pages = copy.deepcopy(batch.pages or [])
        page = next((p for p in pages if p["page_id"] == pid), None)
        if page is None:
            raise refuse(status.HTTP_404_NOT_FOUND, "page_not_found", "No such page in this batch")
        requests = {r.id: r for r in await self.repo.batch_requests(batch.id, for_update=True)}
        source_id = _uuid(page.get("request_id"))
        for rid in (source_id, target):
            if rid is not None and (rid not in requests or requests[rid].status == "issued"):
                raise refuse(status.HTTP_409_CONFLICT, "request_locked", "An issued request's pages cannot change")
        if state in ("held", "excluded") and target is None and not reason.strip() and state == "excluded":
            raise refuse(status.HTTP_422_UNPROCESSABLE_CONTENT, "reason_required", "Say why the page is excluded")

        if source_id is not None:
            src = requests[source_id]
            src.pages = [p for p in src.pages or [] if p["page_id"] != pid]
            src.row_version += 1
        if target is not None:
            dst = requests[target]
            entry = {
                "page_id": pid,
                "doc_type": page.get("doc_type") or "",
                "state": "included" if state == "included" else "excluded",
                "reason": reason[:300],
                "rotation": int(page.get("rotation_suggested") or 0),
            }
            dst.pages = [p for p in dst.pages or [] if p["page_id"] != pid] + [entry]
            dst.row_version += 1
            page.update({"request_id": str(target), "state": entry["state"], "reason": reason[:300], "candidates": []})
        else:
            page.update(
                {
                    "request_id": None,
                    "state": "excluded" if state == "excluded" else "held",
                    "reason": reason[:300] or "moved_by_engineer",
                    "candidates": [],
                }
            )
        batch.pages = pages
        await self.session.flush()
        profile = await self.repo.profile_version(batch.project_id, batch.profile_version)
        for rid in {source_id, target} - {None}:
            await self.refresh(requests[rid], profile, batch)  # type: ignore[index]

    async def add_manual_request(self, batch: IskaniaBatch, user_id: str) -> IskaniaRequest:
        profile = await self.repo.profile_version(batch.project_id, batch.profile_version)
        existing = await self.repo.batch_requests(batch.id)
        index = max((r.packet_index for r in existing), default=-1) + 1
        uid = _uuid(user_id)
        uploader = (await self.repo.user_names({uid})).get(uid, "") if uid else ""
        req = IskaniaRequest(
            project_id=batch.project_id,
            batch_id=batch.id,
            profile_version=batch.profile_version,
            packet_index=index,
            status="draft",
            review_flags=["manual_entry"],
            draft_reference=draft_reference(batch.id, index),
            fields=with_requester(empty_fields(profile.config if profile else {}), uploader),
            pages=[],
            created_by=_uuid(user_id),
        )
        self.session.add(req)
        await self.session.flush()
        await self.refresh(req, profile, batch)
        return req

    # ── Review ───────────────────────────────────────────────────────────

    def page_issues(self, req: IskaniaRequest, batch: IskaniaBatch | None) -> list[dict[str, Any]]:
        issues: list[dict[str, Any]] = []
        included = [p for p in req.pages or [] if p.get("state") == "included"]
        if not included:
            issues.append({"code": "no_pages"})
        elif (
            batch is not None and batch.extraction == "ok" and not any(p.get("doc_type") == "invoice" for p in included)
        ):
            issues.append({"code": "no_invoice_page"})
        if batch is not None:
            for p in batch.pages or []:
                if (
                    p.get("request_id") is None
                    and p.get("state") == "held"
                    and str(req.id) in [str(c) for c in p.get("candidates") or []]
                ):
                    issues.append({"code": "ambiguous_page", "params": {"page": p["page_id"]}})
        return issues

    async def refresh(
        self, req: IskaniaRequest, profile: IskaniaProfile | None, batch: IskaniaBatch | None = None
    ) -> None:
        """Recompute totals and blockers, and bring the denormalised columns up to date."""
        if req.status == "issued":
            return
        if batch is None and req.batch_id is not None:
            batch = await self.repo.get_batch(req.batch_id)
        fields = copy.deepcopy(req.fields or {})
        self._denormalise(req, fields)
        dup = await self.repo.duplicate_invoice(req)
        fields, disagreements, payable = recompute(
            fields,
            copy.deepcopy(req.disagreements or []),
            profile_config=(profile.config if profile else {}) or {},
            review_flags=list(req.review_flags or []),
            page_issues=self.page_issues(req, batch),
            duplicate_of=(dup.number_display or dup.draft_reference) if dup else None,
        )
        req.fields = fields
        req.disagreements = disagreements
        req.payable = payable
        if req.status in ("draft", "needs_review", "ready", "reopened"):
            if req.status != "reopened":
                req.status = "needs_review" if open_blockers(disagreements) else "ready"

    @staticmethod
    def _denormalise(req: IskaniaRequest, fields: dict[str, Any]) -> None:
        def text(name: str) -> str:
            return str((fields.get(name) or {}).get("value") or "")

        req.supplier_name = text("supplier_name")[:255]
        req.supplier_eik = text("supplier_eik")[:20]
        req.invoice_number = text("invoice_number")[:40]
        req.invoice_date = text("invoice_date")[:10]
        req.currency = (text("currency") or "EUR")[:3]

    async def update_request(self, req: IskaniaRequest, body: RequestUpdate, user_id: str) -> IskaniaRequest:
        if req.status == "issued":
            raise refuse(
                status.HTTP_409_CONFLICT, "request_issued", "An issued request cannot be edited; reopen it first"
            )
        if req.status == "cancelled":
            raise refuse(status.HTTP_409_CONFLICT, "request_cancelled", "A cancelled request cannot be edited")
        if body.expected_version != req.row_version:
            raise refuse(
                status.HTTP_409_CONFLICT,
                "version_conflict",
                "The request changed since you opened it",
                current=req.row_version,
            )

        fields = copy.deepcopy(req.fields or {})
        corrections = list(req.corrections or [])
        at = _now().isoformat()
        for name, edit in body.fields.items():
            if name in COMPUTED or name == "work_amount_effective":
                raise refuse(
                    status.HTTP_422_UNPROCESSABLE_CONTENT, "field_read_only", "Totals are computed", field=name
                )
            old = copy.deepcopy(fields.get(name))
            if name in EDITABLE_MONEY:
                fields[name] = self._money_edit(name, edit, old)
            elif name == "vat_rate":
                rate = parse_amount_text(edit.value or "")
                if rate is None:
                    raise refuse(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_amount", "Not a number", field=name)
                fields[name] = {"state": "known", "value": format(rate, "f"), "source": {"kind": "engineer"}}
            elif name in TEXT_FIELDS:
                fields[name] = {
                    "value": self._text_edit(name, edit.value or ""),
                    "source": {"kind": "engineer"},
                    "candidates": (old or {}).get("candidates", {}),
                }
            else:
                raise refuse(status.HTTP_422_UNPROCESSABLE_CONTENT, "unknown_field", "Unknown field", field=name)
            corrections.append(
                {
                    "at": at,
                    "by": user_id,
                    "field": name,
                    "old": _brief(old),
                    "new": _brief(fields[name]),
                    "note": edit.note[:300],
                }
            )

        if body.adjustments is not None:
            adjustments = []
            for adj in body.adjustments:
                value = parse_amount_text(adj.amount)
                if value is None:
                    raise refuse(
                        status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_amount", "Not a number", field="adjustments"
                    )
                adjustments.append(
                    {"label": adj.label.strip(), "amount": format(value, "f"), "source": {"kind": "engineer"}}
                )
            corrections.append(
                {
                    "at": at,
                    "by": user_id,
                    "field": "adjustments",
                    "old": fields.get("adjustments"),
                    "new": adjustments,
                    "note": "",
                }
            )
            fields["adjustments"] = adjustments

        if body.pages is not None:
            current = {p["page_id"]: p for p in req.pages or []}
            if sorted(current) != sorted(p.page_id for p in body.pages):
                raise refuse(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "pages_mismatch",
                    "Use page assignment to move pages between requests",
                )
            new_pages = []
            for edit in body.pages:
                if edit.state == "excluded" and len(edit.reason.strip()) < 3:
                    raise refuse(
                        status.HTTP_422_UNPROCESSABLE_CONTENT,
                        "reason_required",
                        "Say why the page is excluded",
                        page=edit.page_id,
                    )
                entry = {
                    **current[edit.page_id],
                    "state": edit.state,
                    "reason": edit.reason.strip()[:300] if edit.state == "excluded" else "",
                    "rotation": edit.rotation,
                }
                new_pages.append(entry)
            req.pages = new_pages
            if req.batch_id is not None:
                batch = await self.repo.get_batch(req.batch_id, for_update=True)
                if batch is not None:
                    states = {p["page_id"]: p for p in new_pages}
                    pages = copy.deepcopy(batch.pages or [])
                    for p in pages:
                        if p["page_id"] in states:
                            p["state"] = states[p["page_id"]]["state"]
                            p["reason"] = states[p["page_id"]]["reason"]
                    batch.pages = pages

        disagreements = copy.deepcopy(req.disagreements or [])
        by_id = {d["id"]: d for d in disagreements}
        for res in body.resolutions:
            d = by_id.get(res.id)
            if d is None:
                raise refuse(status.HTTP_404_NOT_FOUND, "disagreement_not_found", "No such disagreement", id=res.id)
            if not d.get("acknowledgeable"):
                raise refuse(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "not_acknowledgeable",
                    "This must be fixed, not accepted",
                    id=res.id,
                )
            d["resolved"], d["resolution"] = True, resolution(user_id, res.note)
            corrections.append(
                {
                    "at": at,
                    "by": user_id,
                    "field": f"resolution:{res.id}",
                    "old": None,
                    "new": None,
                    "note": res.note[:300],
                }
            )

        if body.notes is not None:
            req.notes = body.notes
        req.fields = fields
        req.disagreements = disagreements
        req.corrections = corrections[-500:]
        req.row_version += 1
        if req.status == "draft":
            req.status = "needs_review"
        profile = await self.repo.profile_version(req.project_id, req.profile_version)
        await self.refresh(req, profile)
        await self.session.flush()
        return req

    @staticmethod
    def _money_edit(name: str, edit: Any, old: dict[str, Any] | None) -> dict[str, Any]:
        candidates = (old or {}).get("candidates", {})
        if edit.state in ("absent", "unknown"):
            return {"state": edit.state, "value": None, "source": {"kind": "engineer"}, "candidates": candidates}
        value = parse_amount_text(edit.value or "")
        if value is None:
            raise refuse(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_amount", "Not a number", field=name)
        return {"state": "known", "value": format(value, "f"), "source": {"kind": "engineer"}, "candidates": candidates}

    @staticmethod
    def _text_edit(name: str, value: str) -> str:
        value = value.strip()
        if name in ("invoice_date", "service_date", "period_from", "period_to") and value:
            m = _DATE_DMY.match(value)
            if m:
                value = f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
            try:
                date.fromisoformat(value)
            except ValueError as exc:
                raise refuse(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_date", "Not a date", field=name) from exc
        if name in ("supplier_eik", "client_eik") and value:
            value = "".join(ch for ch in value if ch.isdigit())
            if len(value) not in (9, 10, 13):
                raise refuse(
                    status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_eik", "An ЕИК has 9 or 13 digits", field=name
                )
        if name == "currency":
            value = value.upper()[:3]
        return value[:1000]

    # ── Confirmation ─────────────────────────────────────────────────────

    async def confirm(self, request_id: uuid.UUID, body: ConfirmBody, user_id: str) -> tuple[IskaniaRequest, bool]:
        """Freeze, number and mark issued, once. Returns the request and whether this call issued it."""
        self.require_enabled()
        req = await self.get_request_checked(request_id, user_id, for_update=True)
        if req.status == "issued":
            # A repeated confirmation, whatever its key: never a second record.
            return req, False
        if req.status == "cancelled":
            raise refuse(status.HTTP_409_CONFLICT, "request_cancelled", "A cancelled request cannot be issued")
        if body.expected_version != req.row_version:
            raise refuse(
                status.HTTP_409_CONFLICT,
                "version_conflict",
                "The request changed since you opened it",
                current=req.row_version,
            )
        profile = await self.repo.profile_version(req.project_id, req.profile_version) or await self.profile_for_work(
            req.project_id
        )
        batch = await self.repo.get_batch(req.batch_id) if req.batch_id else None
        await self.refresh(req, profile, batch)
        blockers = open_blockers(req.disagreements or [])
        if blockers:
            await self.session.flush()
            raise refuse(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "blocked",
                "Resolve the open items before issuing",
                count=len(blockers),
                first=blockers[0]["code"],
            )

        cfg = ProfileConfig.model_validate(profile.config or {})
        if req.number is None:
            # A reopened request keeps the number it was first issued with.
            series = cfg.numbering.series
            number = await self.repo.reserve_number(req.project_id, series, cfg.numbering.start_at)
            digits = str(number).zfill(cfg.numbering.width) if cfg.numbering.width else str(number)
            req.series, req.number, req.number_display = series, number, f"{cfg.numbering.prefix}{digits}"

        req.issue_version += 1
        payable = req.payable
        issued_at = _now()
        names = await self.repo.project_names({req.project_id})
        file_keys = {p["page_id"]: p for p in (batch.pages if batch else [])}
        pages = []
        for p in req.pages or []:
            if p.get("state") != "included":
                continue
            meta = file_keys.get(p["page_id"], {})
            pages.append(
                {
                    "page_id": p["page_id"],
                    "doc_type": p.get("doc_type") or meta.get("doc_type") or "",
                    "rotation": int(p.get("rotation") or 0),
                    "file_key": meta.get("file_key"),
                    "file_name": meta.get("file_name", ""),
                    "page_index": meta.get("page_index"),
                }
            )
        if any(not p["file_key"] for p in pages):
            raise refuse(status.HTTP_409_CONFLICT, "page_source_missing", "A page's original file is missing")
        req.frozen = {
            "issue_version": req.issue_version,
            "number": req.number,
            "series": req.series,
            "number_display": req.number_display,
            "draft_reference": req.draft_reference,
            "fields": copy.deepcopy(req.fields),
            "pages": pages,
            "profile_version": profile.version,
            "profile": copy.deepcopy(profile.config or {}),
            "project_name": names.get(req.project_id, ""),
            "logo_key": profile.logo_key,
            "issued_at": issued_at.isoformat(),
            "issued_by": user_id,
            "verification_code": verification_code(
                str(req.id), req.issue_version, format(payable, "f") if payable is not None else "", req.invoice_number
            ),
        }
        req.status = "issued"
        req.idempotency_key = body.idempotency_key
        req.issued_at = issued_at
        req.issued_by = _uuid(user_id)
        req.outputs = initial_outputs()
        req.signed_covers = [
            dict(c, status="stale")
            if c.get("status") in ("pending", "accepted") and int(c.get("issue_version") or 0) < req.issue_version
            else c
            for c in req.signed_covers or []
        ]
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise refuse(
                status.HTTP_409_CONFLICT, "confirmation_conflict", "This confirmation key or number is already used"
            ) from exc
        return req, True

    async def reopen(self, req: IskaniaRequest, user_id: str) -> IskaniaRequest:
        if req.status != "issued":
            raise refuse(status.HTTP_409_CONFLICT, "not_issued", "Only an issued request can be reopened")
        req.status = "reopened"
        req.idempotency_key = None
        req.row_version += 1
        req.corrections = list(req.corrections or []) + [
            {"at": _now().isoformat(), "by": user_id, "field": "status", "old": "issued", "new": "reopened", "note": ""}
        ]
        await self.session.flush()
        return req

    # ── Signed covers ────────────────────────────────────────────────────

    async def upload_signed_cover(
        self, req: IskaniaRequest, data: bytes, filename: str, user_id: str
    ) -> dict[str, Any]:
        if req.status != "issued" or (req.outputs or {}).get("pdf", {}).get("status") != "done":
            raise refuse(status.HTTP_409_CONFLICT, "not_issued", "Issue the request and generate its PDF first")
        if data.startswith(b"%PDF"):
            try:
                info = inspect_pdf(data)
            except PdfRejected as exc:
                raise refuse(status.HTTP_422_UNPROCESSABLE_CONTENT, f"pdf_{exc.code}", str(exc), file=filename) from exc
            if info.page_count != 1:
                raise refuse(
                    status.HTTP_422_UNPROCESSABLE_CONTENT, "signed_cover_one_page", "Upload only the signed first page"
                )
            pdf = data
        else:
            try:
                pdf = image_to_pdf_page(data)
            except Exception as exc:  # noqa: BLE001
                raise refuse(
                    status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "signed_cover_type", "Upload a PDF or an image of the page"
                ) from exc
        cover_id = uuid.uuid4().hex[:12]
        key = keys.signed_cover(req.project_id, req.id, cover_id)
        await get_storage_backend().put(key, pdf)
        frozen = req.frozen or {}
        expected = {
            "request_number": str(frozen.get("number_display") or ""),
            "invoice_number": str(req.invoice_number),
            "payable": format(req.payable, "f") if req.payable is not None else "",
            "currency": req.currency,
            "verification_code": str(frozen.get("verification_code") or ""),
        }
        reading: dict[str, Any] | None = None
        read_error: str | None = None
        available, _reason = self.extraction_state()
        if available:
            from app.modules.iskania.anthropic_reader import ImagePart, ReaderError
            from app.modules.iskania.pages import READ_LONG_EDGE, fit, render_page, to_jpeg
            from app.modules.iskania.prompts import SIGNED_COVER_SYSTEM
            from app.modules.iskania.readings import SIGNED_COVER_SCHEMA, SignedCoverReading

            reader = reader_from_settings(self.settings)
            try:
                jpeg = to_jpeg(fit(render_page(pdf, 0), READ_LONG_EDGE))
                answer, record = await reader.read(  # type: ignore[union-attr]
                    system=SIGNED_COVER_SYSTEM,
                    parts=[ImagePart(label="Signed page", jpeg=jpeg)],
                    schema=SIGNED_COVER_SCHEMA,
                    model_cls=SignedCoverReading,
                    max_tokens=1500,
                )
                reading = answer.model_dump()
                reading["_usage"] = record.to_json()
            except ReaderError as exc:
                read_error = exc.code
        checks = []
        for name, want in expected.items():
            found = (
                None
                if reading is None
                else str(reading.get(name if name != "request_number" else "request_number") or "")
            )
            if name == "payable" and found:
                parsed = parse_amount_text(found)
                ok = parsed is not None and want != "" and parsed == Decimal(want)
            elif name == "verification_code" and found is not None:
                ok = found.replace(" ", "").upper() == want.upper()
            else:
                ok = found is not None and found.replace(" ", "") == want.replace(" ", "")
            checks.append({"field": name, "expected": want, "found": found, "ok": ok if reading is not None else None})
        stale = False
        if reading is not None and reading.get("verification_code"):
            code = str(reading["verification_code"]).replace(" ", "").upper()
            parts = code.split("-")
            if len(parts) == 4 and parts[2].isdigit() and int(parts[2]) != req.issue_version:
                stale = True
        entry = {
            "id": cover_id,
            "key": key,
            "file_name": filename[:255],
            "uploaded_by": user_id,
            "at": _now().isoformat(),
            "issue_version": req.issue_version,
            "checks": checks,
            "reading_error": read_error,
            "signature_seen": None if reading is None else bool(reading.get("has_handwritten_signature")),
            "status": "stale" if stale else "pending",
        }
        req.signed_covers = list(req.signed_covers or []) + [entry]
        await self.session.flush()
        return entry

    async def accept_signed_cover(
        self, req: IskaniaRequest, cover_id: str, confirm_match: bool, user_id: str
    ) -> dict[str, Any]:
        from app.modules.iskania.assembly import replace_cover

        covers = copy.deepcopy(req.signed_covers or [])
        entry = next((c for c in covers if c["id"] == cover_id), None)
        if entry is None:
            raise refuse(status.HTTP_404_NOT_FOUND, "not_found", "Not found")
        if entry["status"] != "pending" or int(entry["issue_version"]) != req.issue_version or req.status != "issued":
            raise refuse(
                status.HTTP_409_CONFLICT,
                "signed_cover_stale",
                "This signed page belongs to an earlier version of the request",
            )
        if not confirm_match:
            raise refuse(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "confirm_match_required",
                "Confirm that the signed page matches this request",
            )
        if any(c.get("ok") is False for c in entry["checks"]):
            raise refuse(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "signed_cover_mismatch",
                "The signed page does not match this request",
            )
        storage = get_storage_backend()
        outputs = copy.deepcopy(req.outputs or {})
        packet_key = outputs.get("pdf", {}).get("key")
        if not packet_key:
            raise refuse(status.HTTP_409_CONFLICT, "not_issued", "The request has no PDF yet")
        packet = await storage.get(packet_key)
        signed = await storage.get(entry["key"])
        new_packet = replace_cover(packet, signed)
        signed_index = sum(1 for c in covers if c.get("status") == "accepted") + 1
        new_key = keys.packet(req.project_id, req.id, req.issue_version, f"-signed{signed_index}")
        await storage.put(new_key, new_packet)
        history = list(outputs["pdf"].get("history") or []) + [{"key": packet_key, "at": outputs["pdf"].get("at")}]
        outputs["pdf"].update(
            {
                "key": new_key,
                "sha256": hashlib.sha256(new_packet).hexdigest(),
                "signed": True,
                "at": _now().isoformat(),
                "history": history,
            }
        )
        for c in covers:
            if c.get("status") == "accepted":
                c["status"] = "superseded"
        entry.update({"status": "accepted", "accepted_by": user_id, "accepted_at": _now().isoformat()})
        for i, c in enumerate(covers):
            if c["id"] == cover_id:
                covers[i] = entry
        req.signed_covers = covers
        req.outputs = outputs
        await self.session.flush()
        return entry


def _looks_like_pdf(data: bytes) -> bool:
    return data.startswith(b"%PDF-") or b"%PDF-" in data[:1024]


def _photo_as_pdf(data: bytes, name: str) -> tuple[bytes, str]:
    """A photographed or scanned page as a one-page PDF, or a refusal naming the file."""
    try:
        pdf = image_to_pdf_page(data)
    except Exception as exc:  # noqa: BLE001 - anything Pillow cannot open is not a page we can use
        raise refuse(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "file_type",
            "Only PDF files and photos of pages are accepted",
            file=name,
        ) from exc
    stem = name.rsplit(".", 1)[0] if "." in name else name
    return pdf, f"{stem or 'photo'}.pdf"[:255]


def draft_reference(batch_id: uuid.UUID, index: int) -> str:
    return f"ЧЕРН-{batch_id.hex[:6].upper()}-{index + 1}"


def _brief(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: value.get(k) for k in ("state", "value") if k in value}
    return value


def payable_text(req: IskaniaRequest) -> str:
    return format_money(req.payable)


__all__ = ["IskaniaService", "draft_reference"]
