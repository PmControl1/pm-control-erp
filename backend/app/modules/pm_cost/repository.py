"""Data-access layer for PM Cost financials permissions."""

from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.pm_cost.models import PMMemberFinancials


class MemberFinancialsRepository:
    """Async repository for ``pm_member_financials`` rows."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_grant(
        self,
        project_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> PMMemberFinancials | None:
        """Return the financials grant row for *(project_id, user_id)*, or None."""
        stmt = select(PMMemberFinancials).where(
            PMMemberFinancials.project_id == project_id,
            PMMemberFinancials.user_id == user_id,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def has_grant(self, project_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        """Return True iff a financials grant row exists for *(project_id, user_id)*."""
        stmt = (
            select(PMMemberFinancials.id)
            .where(
                PMMemberFinancials.project_id == project_id,
                PMMemberFinancials.user_id == user_id,
            )
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none() is not None

    async def list_for_project(self, project_id: uuid.UUID) -> list[PMMemberFinancials]:
        """List all financials grant rows for a project, oldest first."""
        stmt = (
            select(PMMemberFinancials)
            .where(PMMemberFinancials.project_id == project_id)
            .order_by(PMMemberFinancials.granted_at, PMMemberFinancials.id)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def grant(
        self,
        project_id: uuid.UUID,
        user_id: uuid.UUID,
        granted_by: uuid.UUID | None,
    ) -> PMMemberFinancials:
        """Create a grant row if not already present (idempotent)."""
        existing = await self.get_grant(project_id, user_id)
        if existing is not None:
            return existing
        row = PMMemberFinancials(
            project_id=project_id,
            user_id=user_id,
            granted_by=granted_by,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def revoke(self, project_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        """Delete the grant row for *(project_id, user_id)*. Returns True if a row was deleted."""
        result = await self.session.execute(
            delete(PMMemberFinancials).where(
                PMMemberFinancials.project_id == project_id,
                PMMemberFinancials.user_id == user_id,
            )
        )
        return bool(getattr(result, "rowcount", 0))

    async def granted_project_ids_for_user(self, user_id: uuid.UUID) -> set[uuid.UUID]:
        """Return all project IDs for which *user_id* has a financials grant row."""
        stmt = select(PMMemberFinancials.project_id).where(PMMemberFinancials.user_id == user_id)
        rows = (await self.session.execute(stmt)).scalars().all()
        return {r if isinstance(r, uuid.UUID) else uuid.UUID(str(r)) for r in rows}
