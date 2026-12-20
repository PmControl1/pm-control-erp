"""Processing of one upload, in stages that are stored as they finish.

    received -> rendered -> read_a -> grouped -> read_b -> done

Each stage writes its result to the batch row before the next starts, and a
resumed batch starts from the first stage without a stored result. A restart
therefore never repeats a model call whose answer is already saved, and a
failure at reading B for the third packet keeps the first two.

When extraction is not available (no key, real-document egress switched off,
or the module off), the batch skips the readings and comes back as one manual
request holding every page, so the engineer can still review, correct and
issue by hand.
"""

from __future__ import annotations

import copy
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from app.config import Settings, get_settings
from app.core.storage import get_storage_backend
from app.modules.iskania import keys
from app.modules.iskania.anthropic_reader import AnthropicReader, ImagePart, ReaderError, TextPart, reader_from_settings
from app.modules.iskania.grouping import PageRef, group_pages
from app.modules.iskania.models import IskaniaBatch, IskaniaRequest
from app.modules.iskania.pages import (
    PREVIEW_LONG_EDGE,
    READ_LONG_EDGE,
    THUMB_LONG_EDGE,
    detail_crops,
    embedded_text,
    fit,
    is_wide,
    render_page,
    rotate,
    to_jpeg,
)
from app.modules.iskania.prompts import READ_A_SYSTEM, READ_B_SYSTEM
from app.modules.iskania.readings import (
    READ_A_SCHEMA,
    READ_B_SCHEMA,
    PageCoverageError,
    PageReading,
    ReadingA,
    ReadingB,
    check_page_coverage,
)
from app.modules.iskania.reconcile import build_fields, empty_fields, with_requester
from app.modules.iskania.repository import IskaniaRepository

logger = logging.getLogger(__name__)

#: Images per reading-A request, crops included. Well under the provider's limit.
READ_A_IMAGES_PER_CALL = 16
#: Images per reading-B request. A packet larger than this is read in its most
#: relevant pages and flagged, never silently cut.
READ_B_MAX_IMAGES = 20
MAX_ATTEMPTS = 3

STAGES = ("received", "rendered", "read_a", "grouped", "read_b", "done")


def _now() -> datetime:
    return datetime.now(UTC)


class _Fatal(Exception):
    """A failure that retrying the same batch cannot fix."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


async def process_batch(
    batch_id: uuid.UUID,
    *,
    session_factory: Any = None,
    settings: Settings | None = None,
    reader: AnthropicReader | None = None,
) -> None:
    """Run a batch from wherever it stopped. Safe to call twice: only one caller claims it."""
    if session_factory is None:
        from app.database import async_session_factory as session_factory
    settings = settings or get_settings()

    async with session_factory() as session:
        claimed = await IskaniaRepository(session).claim_batch(batch_id)
        await session.commit()
    if not claimed:
        return

    try:
        await _run(batch_id, session_factory, settings, reader)
    except ReaderError as exc:
        await _fail(session_factory, batch_id, exc.code, exc.safe_message, retryable=exc.retryable)
    except _Fatal as exc:
        await _fail(session_factory, batch_id, exc.code, str(exc), retryable=False)
    except Exception as exc:  # noqa: BLE001 - recorded on the batch, never lost
        logger.exception("iskania batch %s failed", batch_id)
        await _fail(session_factory, batch_id, "processing_error", type(exc).__name__, retryable=True)


async def _fail(session_factory: Any, batch_id: uuid.UUID, code: str, message: str, *, retryable: bool) -> None:
    async with session_factory() as session:
        batch = await IskaniaRepository(session).get_batch(batch_id, for_update=True)
        if batch is None:
            return
        if retryable and batch.attempt < MAX_ATTEMPTS:
            batch.status = "queued"
        else:
            batch.status = "failed"
            batch.finished_at = _now()
        batch.error_code = code
        batch.safe_error = message[:500]
        await session.commit()
    if retryable:
        from app.modules.iskania.jobs import schedule_later

        schedule_later(batch_id)


async def _save(session_factory: Any, batch_id: uuid.UUID, **values: Any) -> IskaniaBatch:
    async with session_factory() as session:
        batch = await IskaniaRepository(session).get_batch(batch_id, for_update=True)
        assert batch is not None
        for k, v in values.items():
            setattr(batch, k, v)
        batch.heartbeat_at = _now()
        await session.commit()
        await session.refresh(batch)
        session.expunge(batch)
        return batch


async def _load(session_factory: Any, batch_id: uuid.UUID) -> tuple[IskaniaBatch, dict[str, Any]]:
    async with session_factory() as session:
        repo = IskaniaRepository(session)
        batch = await repo.get_batch(batch_id)
        if batch is None:
            raise _Fatal("batch_missing", "The batch no longer exists")
        profile = await repo.profile_version(batch.project_id, batch.profile_version)
        session.expunge(batch)
        return batch, copy.deepcopy(profile.config if profile else {})


async def _run(batch_id: uuid.UUID, session_factory: Any, settings: Settings, reader: AnthropicReader | None) -> None:
    batch, profile_cfg = await _load(session_factory, batch_id)
    storage = get_storage_backend()
    originals: dict[str, bytes] = {}

    async def original(key: str) -> bytes:
        if key not in originals:
            originals[key] = await storage.get(key)
        return originals[key]

    # ── Render working images ────────────────────────────────────────────
    if batch.stage == "received":
        pages = copy.deepcopy(batch.pages)
        for p in pages:
            data = await original(p["file_key"])
            image = render_page(data, p["page_index"] - 1)
            preview_key = keys.page_image(batch.project_id, batch.id, p["page_id"], "preview")
            thumb_key = keys.page_image(batch.project_id, batch.id, p["page_id"], "thumb")
            await storage.put(preview_key, to_jpeg(fit(image, PREVIEW_LONG_EDGE)))
            await storage.put(thumb_key, to_jpeg(fit(image, THUMB_LONG_EDGE), quality=75))
            p["images"] = {"preview": preview_key, "thumb": thumb_key}
            p["wide"] = is_wide(image)
        batch = await _save(session_factory, batch_id, pages=pages, stage="rendered", progress=15)

    available = batch.extraction == "pending"
    if available:
        reader = reader or reader_from_settings(settings)
        if reader is None or not settings.iskania_allow_external_processing or not settings.iskania_enabled:
            available = False
            batch = await _save(session_factory, batch_id, extraction="unavailable")

    if not available:
        await _manual(session_factory, batch_id, profile_cfg)
        return

    assert reader is not None

    # ── Reading A: classify and extract, in chunks ───────────────────────
    if batch.stage == "rendered":
        reading_a = copy.deepcopy(batch.reading_a or {})
        done_pages = set((reading_a.get("pages") or {}).keys())
        todo = [p for p in batch.pages if p["page_id"] not in done_pages]
        usage = copy.deepcopy(batch.usage or {})
        for chunk in _chunks(todo, READ_A_IMAGES_PER_CALL):
            parts: list[TextPart | ImagePart] = [
                TextPart(f"{len(chunk)} pages follow. Page ids in order: {', '.join(p['page_id'] for p in chunk)}.")
            ]
            for p in chunk:
                data = await original(p["file_key"])
                image = render_page(data, p["page_index"] - 1)
                label = f"Page {p['page_id']} (file {p['file_index']}, page {p['page_index']})"
                parts.append(ImagePart(label=label, jpeg=to_jpeg(fit(image, READ_LONG_EDGE))))
                if p.get("wide"):
                    for crop_label, crop in detail_crops(image)[:4]:
                        parts.append(
                            ImagePart(
                                label=f"Page {p['page_id']} detail, {crop_label}",
                                jpeg=to_jpeg(fit(crop, READ_LONG_EDGE)),
                            )
                        )
                text = embedded_text(data, p["page_index"] - 1, limit=1500) if p.get("text_chars") else ""
                if text:
                    parts.append(
                        TextPart(f"Text layer of page {p['page_id']} (a clue only, may be incomplete): {text}")
                    )
            answer, record = await reader.read(
                system=READ_A_SYSTEM, parts=parts, schema=READ_A_SCHEMA, model_cls=ReadingA, max_tokens=12000
            )
            try:
                check_page_coverage(answer, [p["page_id"] for p in chunk])
            except PageCoverageError as exc:
                raise ReaderError(
                    "page_coverage", "The reading did not account for every page", retryable=True
                ) from exc
            reading_a.setdefault("pages", {}).update({r.page_id: r.model_dump() for r in answer.pages})
            usage.setdefault("read_a", []).append(record.to_json())
            progress = 15 + int(45 * len(reading_a["pages"]) / max(len(batch.pages), 1))
            batch = await _save(
                session_factory, batch_id, reading_a=reading_a, usage=usage, progress=progress, model=record.model
            )
        batch = await _save(session_factory, batch_id, stage="read_a", progress=60)

    readings = {pid: PageReading.model_validate(r) for pid, r in (batch.reading_a.get("pages") or {}).items()}

    # ── Group pages into proposed requests ───────────────────────────────
    if batch.stage == "read_a":
        refs = [PageRef(p["page_id"], p["file_index"], p["page_index"], p["order"]) for p in batch.pages]
        client_eiks = {c.get("eik") for c in profile_cfg.get("clients") or [] if c.get("eik")}
        order = (profile_cfg.get("documents") or {}).get("attachment_order") or None
        result = group_pages(
            refs,
            readings,
            client_eiks=client_eiks,
            **({"attachment_order": order} if order else {}),
            currency=(profile_cfg.get("money") or {}).get("currency", "EUR"),
        )
        for g in result.groups:
            if any(link.get("how") == "single_invoice" for link in g.links):
                g.flags.append("single_invoice_attach")
        pages = copy.deepcopy(batch.pages)
        by_id = {p["page_id"]: p for p in pages}
        for pid, r in readings.items():
            by_id[pid]["doc_type"] = r.doc_type
            by_id[pid]["rotation_suggested"] = r.rotation
        batch = await _save(
            session_factory,
            batch_id,
            groups=[g.to_json() for g in result.groups],
            reading_b={"pool": result.pool},
            pages=pages,
            stage="grouped",
            progress=65,
        )

    # ── Reading B: money only, per packet, without A's answers ───────────
    if batch.stage == "grouped":
        reading_b = copy.deepcopy(batch.reading_b or {})
        usage = copy.deepcopy(batch.usage or {})
        groups = batch.groups or []
        by_id = {p["page_id"]: p for p in batch.pages}
        for g in groups:
            key = str(g["index"])
            if key in reading_b.get("packets", {}):
                continue
            if "credit_note" in g.get("flags", []):
                reading_b.setdefault("packets", {})[key] = {"skipped": "manual_review"}
                continue
            pages = [p for p in g["pages"] if p["state"] == "included"]
            parts: list[TextPart | ImagePart] = [
                TextPart(
                    f"This request has {len(pages)} pages. Page ids in order: {', '.join(p['page_id'] for p in pages)}."
                )
            ]
            images = 0
            truncated = False
            for p in pages:
                meta = by_id[p["page_id"]]
                data = await original(meta["file_key"])
                image = rotate(render_page(data, meta["page_index"] - 1), int(meta.get("rotation_suggested") or 0))
                if images >= READ_B_MAX_IMAGES:
                    truncated = True
                    break
                parts.append(ImagePart(label=f"Page {p['page_id']}", jpeg=to_jpeg(fit(image, READ_LONG_EDGE))))
                images += 1
                if meta.get("wide"):
                    for crop_label, crop in detail_crops(image)[:4]:
                        if images >= READ_B_MAX_IMAGES:
                            truncated = True
                            break
                        parts.append(
                            ImagePart(
                                label=f"Page {p['page_id']} detail, {crop_label}",
                                jpeg=to_jpeg(fit(crop, READ_LONG_EDGE)),
                            )
                        )
                        images += 1
            answer, record = await reader.read(
                system=READ_B_SYSTEM, parts=parts, schema=READ_B_SCHEMA, model_cls=ReadingB, max_tokens=6000
            )
            reading_b.setdefault("packets", {})[key] = {"reading": answer.model_dump(), "truncated": truncated}
            usage.setdefault("read_b", []).append(record.to_json())
            progress = 65 + int(30 * len(reading_b["packets"]) / max(len(groups), 1))
            batch = await _save(session_factory, batch_id, reading_b=reading_b, usage=usage, progress=progress)
        batch = await _save(session_factory, batch_id, stage="read_b", progress=95)

    # ── Requests for review ──────────────────────────────────────────────
    if batch.stage == "read_b":
        await _create_requests(session_factory, batch_id, readings, profile_cfg)


async def _create_requests(
    session_factory: Any, batch_id: uuid.UUID, readings: dict[str, PageReading], profile_cfg: dict[str, Any]
) -> None:
    from app.modules.iskania.service import IskaniaService, draft_reference

    async with session_factory() as session:
        repo = IskaniaRepository(session)
        batch = await repo.get_batch(batch_id, for_update=True)
        assert batch is not None
        existing = {r.packet_index: r for r in await repo.batch_requests(batch_id)}
        uploader = await _uploader_name(repo, batch)
        packets = (batch.reading_b or {}).get("packets") or {}
        pages = copy.deepcopy(batch.pages)
        by_id = {p["page_id"]: p for p in pages}
        created: dict[int, IskaniaRequest] = {}
        for g in batch.groups or []:
            index = int(g["index"])
            if index in existing:
                created[index] = existing[index]
                continue
            packet = packets.get(str(index)) or {}
            reading_b = ReadingB.model_validate(packet["reading"]) if packet.get("reading") else None
            fields, disagreements = build_fields(g, readings, reading_b, profile_cfg)
            fields = with_requester(fields, uploader)
            if packet.get("truncated"):
                disagreements.append(_dis("read_b_truncated"))
            req = IskaniaRequest(
                project_id=batch.project_id,
                batch_id=batch.id,
                profile_version=batch.profile_version,
                packet_index=index,
                status="draft",
                review_flags=list(g.get("flags") or []),
                draft_reference=draft_reference(batch.id, index),
                fields=fields,
                disagreements=disagreements,
                pages=[
                    {
                        "page_id": p["page_id"],
                        "doc_type": p["doc_type"],
                        "state": p["state"],
                        "reason": p.get("reason", ""),
                        "rotation": int(by_id[p["page_id"]].get("rotation_suggested") or 0),
                    }
                    for p in g["pages"]
                ],
                created_by=batch.created_by,
            )
            session.add(req)
            await session.flush()
            created[index] = req
            for p in g["pages"]:
                by_id[p["page_id"]].update(
                    {"request_id": str(req.id), "state": p["state"], "reason": p.get("reason", ""), "candidates": []}
                )

        for entry in (batch.reading_b or {}).get("pool") or []:
            page = by_id[entry["page_id"]]
            page.update(
                {
                    "request_id": None,
                    "state": entry["state"],
                    "reason": entry["reason"],
                    "candidates": [str(created[i].id) for i in entry.get("candidates") or [] if i in created],
                }
            )
        batch.pages = pages
        batch.stage = "done"
        batch.status = "review"
        batch.extraction = "ok"
        batch.progress = 100
        batch.finished_at = _now()
        batch.error_code = None
        batch.safe_error = None
        await session.flush()

        service = IskaniaService(session)
        profile = await repo.profile_version(batch.project_id, batch.profile_version)
        for req in created.values():
            await service.refresh(req, profile, batch)
        await session.commit()


async def _uploader_name(repo: IskaniaRepository, batch: IskaniaBatch) -> str:
    if batch.created_by is None:
        return ""
    return (await repo.user_names({batch.created_by})).get(batch.created_by, "")


async def _manual(session_factory: Any, batch_id: uuid.UUID, profile_cfg: dict[str, Any]) -> None:
    """No reading available: one manual request holding every page, for review by hand."""
    from app.modules.iskania.service import IskaniaService, draft_reference

    async with session_factory() as session:
        repo = IskaniaRepository(session)
        batch = await repo.get_batch(batch_id, for_update=True)
        assert batch is not None
        existing = await repo.batch_requests(batch_id)
        if existing:
            req = existing[0]
        else:
            req = IskaniaRequest(
                project_id=batch.project_id,
                batch_id=batch.id,
                profile_version=batch.profile_version,
                packet_index=0,
                status="draft",
                review_flags=["manual_entry"],
                draft_reference=draft_reference(batch.id, 0),
                fields=with_requester(empty_fields(profile_cfg), await _uploader_name(repo, batch)),
                pages=[
                    {"page_id": p["page_id"], "doc_type": "", "state": "included", "reason": "", "rotation": 0}
                    for p in sorted(batch.pages, key=lambda x: x["order"])
                ],
                created_by=batch.created_by,
            )
            session.add(req)
            await session.flush()
        pages = copy.deepcopy(batch.pages)
        for p in pages:
            p.update({"request_id": str(req.id), "state": "included", "reason": "", "candidates": []})
        batch.pages = pages
        batch.stage = "done"
        batch.status = "review"
        batch.progress = 100
        batch.finished_at = _now()
        if batch.extraction == "pending":
            batch.extraction = "unavailable"
        await session.flush()
        profile = await repo.profile_version(batch.project_id, batch.profile_version)
        await IskaniaService(session).refresh(req, profile, batch)
        await session.commit()


def _chunks(pages: list[dict[str, Any]], images_per_call: int) -> list[list[dict[str, Any]]]:
    """Split pages so that no call carries more images than allowed, crops counted."""
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    count = 0
    for p in pages:
        weight = 5 if p.get("wide") else 1
        if current and count + weight > images_per_call:
            chunks.append(current)
            current, count = [], 0
        current.append(p)
        count += weight
    if current:
        chunks.append(current)
    return chunks


def _dis(code: str) -> dict[str, Any]:
    return {
        "id": code,
        "code": code,
        "field": "",
        "blocking": True,
        "params": {},
        "acknowledgeable": False,
        "resolved": False,
        "resolution": None,
        "origin": "reading",
    }
