"""Database access of the payment-request module. No business rules live here."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.iskania.models import (
    IskaniaBatch,
    IskaniaNumberSeries,
    IskaniaProfile,
    IskaniaRegisterRevision,
    IskaniaRequest,
)

#: A batch whose worker has not reported for this long is considered abandoned.
STALE_AFTER = timedelta(minutes=10)


def _lock_key(project_id: uuid.UUID, scope: str) -> int:
    """A signed 64-bit advisory-lock key for one project and one purpose."""
    raw = uuid.uuid5(project_id, f"iskania:{scope}").int >> 64
    return raw - (1 << 64) if raw >= (1 << 63) else raw


class IskaniaRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ── Profiles ─────────────────────────────────────────────────────────

    async def current_profile(self, project_id: uuid.UUID) -> IskaniaProfile | None:
        stmt = select(IskaniaProfile).where(
            IskaniaProfile.project_id == project_id, IskaniaProfile.is_current.is_(True)
        )
        return (await self.session.execute(stmt)).scalars().first()

    async def profile_version(self, project_id: uuid.UUID, version: int) -> IskaniaProfile | None:
        stmt = select(IskaniaProfile).where(IskaniaProfile.project_id == project_id, IskaniaProfile.version == version)
        return (await self.session.execute(stmt)).scalars().first()

    async def current_profiles(self, project_ids: set[uuid.UUID] | None = None) -> list[IskaniaProfile]:
        stmt = select(IskaniaProfile).where(IskaniaProfile.is_current.is_(True))
        if project_ids is not None:
            if not project_ids:
                return []
            stmt = stmt.where(IskaniaProfile.project_id.in_(project_ids))
        return list((await self.session.execute(stmt)).scalars().all())

    async def lock_project(self, project_id: uuid.UUID, scope: str) -> None:
        """Serialise one kind of work per project until the transaction ends."""
        await self.session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _lock_key(project_id, scope)})

    async def new_profile_version(
        self, current: IskaniaProfile | None, project_id: uuid.UUID, **values: Any
    ) -> IskaniaProfile:
        version = 1
        base: dict[str, Any] = {}
        if current is not None:
            version = current.version + 1
            current.is_current = False
            base = {
                "enabled": current.enabled,
                "config": dict(current.config or {}),
                "template_key": current.template_key,
                "template_sha256": current.template_sha256,
                "template_filename": current.template_filename,
                "logo_key": current.logo_key,
            }
            await self.session.flush()
        base.update(values)
        row = IskaniaProfile(project_id=project_id, version=version, is_current=True, verification={}, **base)
        self.session.add(row)
        await self.session.flush()
        return row

    async def project_names(self, project_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
        if not project_ids:
            return {}
        from app.modules.projects.models import Project

        rows = (await self.session.execute(select(Project.id, Project.name).where(Project.id.in_(project_ids)))).all()
        return {r[0]: r[1] for r in rows}

    async def user_names(self, user_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
        if not user_ids:
            return {}
        from app.modules.users.models import User

        rows = (await self.session.execute(select(User).where(User.id.in_(user_ids)))).scalars().all()
        out: dict[uuid.UUID, str] = {}
        for u in rows:
            out[u.id] = str(getattr(u, "full_name", "") or getattr(u, "email", "") or "")
        return out

    # ── Batches ──────────────────────────────────────────────────────────

    async def get_batch(self, batch_id: uuid.UUID, *, for_update: bool = False) -> IskaniaBatch | None:
        stmt = select(IskaniaBatch).where(IskaniaBatch.id == batch_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await self.session.execute(stmt)).scalars().first()

    async def find_batch_by_fingerprint(self, project_id: uuid.UUID, fingerprint: str) -> IskaniaBatch | None:
        stmt = (
            select(IskaniaBatch)
            .where(
                IskaniaBatch.project_id == project_id,
                IskaniaBatch.upload_fingerprint == fingerprint,
                IskaniaBatch.status != "cancelled",
            )
            .order_by(IskaniaBatch.created_at.desc())
        )
        return (await self.session.execute(stmt)).scalars().first()

    async def list_batches(
        self,
        *,
        project_ids: set[uuid.UUID] | None,
        created_by: uuid.UUID | None,
        statuses: list[str] | None,
        offset: int,
        limit: int,
    ) -> tuple[list[IskaniaBatch], int]:
        stmt = select(IskaniaBatch)
        if project_ids is not None:
            stmt = stmt.where(IskaniaBatch.project_id.in_(project_ids or {uuid.UUID(int=0)}))
        if created_by is not None:
            stmt = stmt.where(IskaniaBatch.created_by == created_by)
        if statuses:
            stmt = stmt.where(IskaniaBatch.status.in_(statuses))
        total = (await self.session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
        rows = (
            await self.session.execute(stmt.order_by(IskaniaBatch.created_at.desc()).offset(offset).limit(limit))
        ).scalars()
        return list(rows.all()), int(total)

    async def claim_batch(self, batch_id: uuid.UUID) -> bool:
        """Take a batch for processing. False when another worker holds it or it is not waiting."""
        now = datetime.now(UTC)
        stmt = (
            update(IskaniaBatch)
            .where(
                IskaniaBatch.id == batch_id,
                or_(
                    IskaniaBatch.status == "queued",
                    (IskaniaBatch.status == "processing")
                    & or_(IskaniaBatch.heartbeat_at.is_(None), IskaniaBatch.heartbeat_at < now - STALE_AFTER),
                ),
            )
            .values(status="processing", heartbeat_at=now, attempt=IskaniaBatch.attempt + 1, started_at=now)
            .execution_options(synchronize_session=False)
        )
        result = await self.session.execute(stmt)
        return (result.rowcount or 0) == 1

    async def resumable_batch_ids(self) -> list[uuid.UUID]:
        now = datetime.now(UTC)
        stmt = select(IskaniaBatch.id).where(
            or_(
                IskaniaBatch.status == "queued",
                (IskaniaBatch.status == "processing")
                & or_(IskaniaBatch.heartbeat_at.is_(None), IskaniaBatch.heartbeat_at < now - STALE_AFTER),
            )
        )
        return list((await self.session.execute(stmt)).scalars().all())

    # ── Requests ─────────────────────────────────────────────────────────

    async def get_request(self, request_id: uuid.UUID, *, for_update: bool = False) -> IskaniaRequest | None:
        stmt = select(IskaniaRequest).where(IskaniaRequest.id == request_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await self.session.execute(stmt)).scalars().first()

    async def batch_requests(self, batch_id: uuid.UUID, *, for_update: bool = False) -> list[IskaniaRequest]:
        stmt = select(IskaniaRequest).where(IskaniaRequest.batch_id == batch_id).order_by(IskaniaRequest.packet_index)
        if for_update:
            stmt = stmt.with_for_update()
        return list((await self.session.execute(stmt)).scalars().all())

    async def duplicate_invoice(self, req: IskaniaRequest) -> IskaniaRequest | None:
        """Another live request for the same supplier invoice on the same project."""
        if not req.invoice_number or not req.supplier_eik:
            return None
        stmt = select(IskaniaRequest).where(
            IskaniaRequest.project_id == req.project_id,
            IskaniaRequest.id != req.id,
            IskaniaRequest.supplier_eik == req.supplier_eik,
            IskaniaRequest.invoice_number == req.invoice_number,
            IskaniaRequest.status != "cancelled",
        )
        return (await self.session.execute(stmt)).scalars().first()

    async def list_requests(
        self,
        *,
        project_ids: set[uuid.UUID] | None,
        project_id: uuid.UUID | None,
        supplier: str | None,
        status: str | None,
        number: str | None,
        date_from: str | None,
        date_to: str | None,
        offset: int,
        limit: int,
    ) -> tuple[list[IskaniaRequest], int]:
        stmt = select(IskaniaRequest)
        if project_ids is not None:
            stmt = stmt.where(IskaniaRequest.project_id.in_(project_ids or {uuid.UUID(int=0)}))
        if project_id is not None:
            stmt = stmt.where(IskaniaRequest.project_id == project_id)
        if supplier:
            like = f"%{supplier.lower()}%"
            stmt = stmt.where(
                or_(func.lower(IskaniaRequest.supplier_name).like(like), IskaniaRequest.supplier_eik == supplier)
            )
        if status:
            stmt = stmt.where(IskaniaRequest.status == status)
        if number:
            like = f"%{number.lower()}%"
            stmt = stmt.where(
                or_(
                    func.lower(func.coalesce(IskaniaRequest.number_display, "")).like(like),
                    func.lower(IskaniaRequest.invoice_number).like(like),
                    func.lower(IskaniaRequest.draft_reference).like(like),
                )
            )
        if date_from:
            stmt = stmt.where(IskaniaRequest.invoice_date >= date_from)
        if date_to:
            stmt = stmt.where(IskaniaRequest.invoice_date <= date_to)
        total = (await self.session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
        rows = (
            await self.session.execute(
                stmt.order_by(IskaniaRequest.issued_at.desc().nulls_last(), IskaniaRequest.created_at.desc())
                .offset(offset)
                .limit(limit)
            )
        ).scalars()
        return list(rows.all()), int(total)

    # ── Numbering ────────────────────────────────────────────────────────

    async def reserve_number(self, project_id: uuid.UUID, series: str, start_at: int = 1) -> int:
        """The next number of a series, reserved inside the caller's transaction."""
        stmt = (
            select(IskaniaNumberSeries)
            .where(IskaniaNumberSeries.project_id == project_id, IskaniaNumberSeries.series == series)
            .with_for_update()
        )
        row = (await self.session.execute(stmt)).scalars().first()
        if row is None:
            await self.lock_project(project_id, f"series:{series}")
            row = (await self.session.execute(stmt)).scalars().first()
            if row is None:
                row = IskaniaNumberSeries(project_id=project_id, series=series, next_number=max(start_at, 1))
                self.session.add(row)
                await self.session.flush()
        if row.next_number < start_at:
            row.next_number = start_at
        number = row.next_number
        row.next_number = number + 1
        await self.session.flush()
        return number

    async def number_taken(self, project_id: uuid.UUID, series: str, number: int) -> bool:
        stmt = select(func.count()).where(
            IskaniaRequest.project_id == project_id, IskaniaRequest.series == series, IskaniaRequest.number == number
        )
        return bool((await self.session.execute(stmt)).scalar_one())

    # ── Register revisions ───────────────────────────────────────────────

    async def latest_revision(self, project_id: uuid.UUID, mode: str) -> IskaniaRegisterRevision | None:
        stmt = (
            select(IskaniaRegisterRevision)
            .where(IskaniaRegisterRevision.project_id == project_id, IskaniaRegisterRevision.mode == mode)
            .order_by(IskaniaRegisterRevision.revision.desc())
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalars().first()

    async def revision(self, project_id: uuid.UUID, revision: int) -> IskaniaRegisterRevision | None:
        stmt = select(IskaniaRegisterRevision).where(
            IskaniaRegisterRevision.project_id == project_id, IskaniaRegisterRevision.revision == revision
        )
        return (await self.session.execute(stmt)).scalars().first()

    async def next_revision_number(self, project_id: uuid.UUID) -> int:
        stmt = select(func.max(IskaniaRegisterRevision.revision)).where(
            IskaniaRegisterRevision.project_id == project_id
        )
        current = (await self.session.execute(stmt)).scalar_one()
        return int(current or 0) + 1
