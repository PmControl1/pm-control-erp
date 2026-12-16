"""Data-access layer for PM Cost permissions and cost data model tables.

Zero writes to ``finance`` or any accounting table (R2). No imports from
``pm_archive`` or ``pm_intake`` (CORE.md section 5).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.party_identifiers.bg import check_eik
from app.modules.pm_cost.models import (
    DEFAULT_AREA_KINDS,
    PMAct,
    PMActivity,
    PMAllocation,
    PMAreaKind,
    PMBudgetLine,
    PMBudgetVersion,
    PMCodeNote,
    PMCommitment,
    PMContingency,
    PMContragentEIK,
    PMEstimate,
    PMInvoice,
    PMMemberFinancials,
    PMPayment,
    PMProjectArea,
    PMProjectSettings,
    PMReferenceArea,
    PMReferenceProject,
    PMReferenceRate,
    PMSettlement,
    PMVariation,
)

_UNSET: Any = object()


def validate_and_normalise_eik(raw_eik: str) -> str:
    """Validate a Bulgarian EIK via ``party_identifiers/bg.py`` and return its normalised digits.

    Strips whitespace/separators and any leading ``BG`` prefix. Raises
    :class:`ValueError` on wrong shape, all-zero input, or failed check digit.
    """
    result = check_eik(raw_eik)
    if not result.valid:
        message = result.details.get("message") or f"Invalid EIK ({result.reason})"
        raise ValueError(message)
    return result.normalised


def _as_uuid(value: uuid.UUID | str) -> uuid.UUID:
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


def _dedupe_uuid_strs(values: Sequence[uuid.UUID | str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for v in values:
        s = str(_as_uuid(v))
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out


# ── T03a: Financials permission grants ──────────────────────────────────────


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


# ── Firm-wide catalogues: pm_activity & pm_area_kind ────────────────────────


class ActivityRepository:
    """Async repository for ``pm_activity`` (firm-wide activity catalogue)."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        *,
        code: str,
        name: str,
        parent_id: uuid.UUID | None = None,
        sort_order: int = 0,
        is_active: bool = True,
    ) -> PMActivity:
        """Create a new activity node with a permanent UUID."""
        cleaned_code = code.strip()
        cleaned_name = name.strip()
        if not cleaned_code or not cleaned_name:
            raise ValueError("Activity code and name must not be blank")
        if is_active:
            existing = await self.get_by_code(cleaned_code, active_only=True)
            if existing is not None:
                raise ValueError(f"Active activity code already exists: {cleaned_code!r}")
        if parent_id is not None and await self.get(parent_id) is None:
            raise LookupError(f"Parent activity not found: {parent_id}")
        row = PMActivity(
            code=cleaned_code,
            name=cleaned_name,
            parent_id=parent_id,
            sort_order=sort_order,
            is_active=is_active,
            replaced_by=None,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def get(self, activity_id: uuid.UUID) -> PMActivity | None:
        """Return an activity by its permanent ID, or None."""
        return await self.session.get(PMActivity, activity_id)

    async def get_by_code(self, code: str, *, active_only: bool = True) -> PMActivity | None:
        """Look up an activity by code (active rows only by default)."""
        stmt = select(PMActivity).where(PMActivity.code == code.strip())
        if active_only:
            stmt = stmt.where(PMActivity.is_active.is_(True))
        stmt = stmt.order_by(PMActivity.is_active.desc(), PMActivity.created_at.desc()).limit(1)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_all(
        self,
        *,
        active_only: bool = False,
        parent_id: uuid.UUID | None | Any = _UNSET,
    ) -> list[PMActivity]:
        """List activities ordered by ``(sort_order, code, id)``."""
        stmt = select(PMActivity)
        if active_only:
            stmt = stmt.where(PMActivity.is_active.is_(True))
        if parent_id is not _UNSET:
            if parent_id is None:
                stmt = stmt.where(PMActivity.parent_id.is_(None))
            else:
                stmt = stmt.where(PMActivity.parent_id == parent_id)
        stmt = stmt.order_by(PMActivity.sort_order, PMActivity.code, PMActivity.id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def _assert_no_parent_cycle(self, activity_id: uuid.UUID, candidate_parent_id: uuid.UUID | None) -> None:
        """Reject making an activity its own ancestor."""
        current = candidate_parent_id
        seen: set[uuid.UUID] = {activity_id}
        while current is not None:
            if current in seen:
                raise ValueError("Activity parent hierarchy cannot contain a cycle")
            seen.add(current)
            parent = await self.get(current)
            if parent is None:
                raise LookupError(f"Parent activity not found: {current}")
            current = parent.parent_id

    async def rename(
        self,
        activity_id: uuid.UUID,
        *,
        code: str | None = None,
        name: str | None = None,
        parent_id: uuid.UUID | None | Any = _UNSET,
        sort_order: int | None = None,
        is_active: bool | None = None,
    ) -> PMActivity:
        """Rename, re-code, reorder, or reparent an activity in place, keeping its permanent ID."""
        row = await self.get(activity_id)
        if row is None:
            raise LookupError(f"Activity not found: {activity_id}")

        target_active = row.is_active if is_active is None else is_active
        target_code = row.code if code is None else code.strip()
        if not target_code:
            raise ValueError("Activity code must not be blank")
        if name is not None:
            cleaned_name = name.strip()
            if not cleaned_name:
                raise ValueError("Activity name must not be blank")
            row.name = cleaned_name

        if target_active and (target_code != row.code or not row.is_active):
            conflict = await self.get_by_code(target_code, active_only=True)
            if conflict is not None and conflict.id != row.id:
                raise ValueError(f"Active activity code already exists: {target_code!r}")

        if parent_id is not _UNSET:
            await self._assert_no_parent_cycle(row.id, parent_id)
            row.parent_id = parent_id

        row.code = target_code
        if sort_order is not None:
            row.sort_order = sort_order
        if is_active is not None:
            row.is_active = is_active

        await self.session.flush()
        return row

    async def split(
        self,
        activity_id: uuid.UUID,
        targets: Sequence[Mapping[str, Any]],
    ) -> tuple[PMActivity, list[PMActivity]]:
        """Split an active activity into two or more new activities.

        Marks the original activity ``is_active = False``, creates the new
        activities (inheriting ``parent_id`` unless a target specifies one),
        and records the new IDs in ``original.replaced_by``.
        """
        if len(targets) < 2:
            raise ValueError("Splitting an activity requires at least two replacement targets")

        source = await self.get(activity_id)
        if source is None:
            raise LookupError(f"Activity not found: {activity_id}")
        if not source.is_active:
            raise ValueError("Cannot split an inactive or already replaced activity")

        normalised_targets: list[dict[str, Any]] = []
        seen_codes: set[str] = set()
        for idx, target in enumerate(targets):
            t_code = str(target["code"]).strip()
            t_name = str(target["name"]).strip()
            if not t_code or not t_name:
                raise ValueError("Each split target must have a non-blank code and name")
            if t_code in seen_codes:
                raise ValueError(f"Duplicate target code in split: {t_code!r}")
            seen_codes.add(t_code)

            conflict = await self.get_by_code(t_code, active_only=True)
            if conflict is not None and conflict.id != source.id:
                raise ValueError(f"Active activity code already exists: {t_code!r}")

            t_parent = (
                target["parent_id"] if "parent_id" in target and target["parent_id"] is not None else source.parent_id
            )
            if t_parent is not None and await self.get(t_parent) is None:
                raise LookupError(f"Parent activity not found: {t_parent}")

            t_sort = target.get("sort_order")
            if t_sort is None:
                t_sort = source.sort_order + idx

            normalised_targets.append(
                {
                    "code": t_code,
                    "name": t_name,
                    "parent_id": t_parent,
                    "sort_order": int(t_sort),
                }
            )

        # Deactivate source first so the partial unique index frees its code if reused.
        source.is_active = False
        await self.session.flush()

        created: list[PMActivity] = []
        for item in normalised_targets:
            child = PMActivity(
                code=item["code"],
                name=item["name"],
                parent_id=item["parent_id"],
                sort_order=item["sort_order"],
                is_active=True,
                replaced_by=None,
            )
            self.session.add(child)
            created.append(child)
        await self.session.flush()

        source.replaced_by = [str(c.id) for c in created]
        await self.session.flush()
        return source, created

    async def get_replacements(self, activity_id: uuid.UUID) -> list[PMActivity]:
        """Resolve ``replaced_by`` IDs for a split/replaced activity."""
        row = await self.get(activity_id)
        if row is None or not row.replaced_by:
            return []
        ids = [_as_uuid(val) for val in row.replaced_by]
        stmt = (
            select(PMActivity)
            .where(PMActivity.id.in_(ids))
            .order_by(PMActivity.sort_order, PMActivity.code, PMActivity.id)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def is_referenced(self, activity_id: uuid.UUID) -> bool:
        """Return True iff any cost record or child activity points at *activity_id*."""
        checks = (
            select(PMBudgetLine.id).where(PMBudgetLine.activity_id == activity_id).limit(1),
            select(PMAllocation.id).where(PMAllocation.activity_id == activity_id).limit(1),
            select(PMEstimate.id).where(PMEstimate.activity_id == activity_id).limit(1),
            select(PMCodeNote.id).where(PMCodeNote.activity_id == activity_id).limit(1),
            select(PMReferenceRate.id).where(PMReferenceRate.activity_id == activity_id).limit(1),
            select(PMActivity.id).where(PMActivity.parent_id == activity_id).limit(1),
        )
        for stmt in checks:
            if (await self.session.execute(stmt)).scalar_one_or_none() is not None:
                return True
        return False

    async def reorder(self, ordered_ids: Sequence[uuid.UUID]) -> list[PMActivity]:
        """Assign sequential ``sort_order`` values (10, 20, ...) to *ordered_ids*."""
        unique_ids = list(dict.fromkeys(ordered_ids))
        if len(unique_ids) != len(ordered_ids):
            raise ValueError("Duplicate activity IDs in reorder list")
        stmt = select(PMActivity).where(PMActivity.id.in_(unique_ids))
        by_id = {row.id: row for row in (await self.session.execute(stmt)).scalars().all()}
        missing = [str(uid) for uid in unique_ids if uid not in by_id]
        if missing:
            raise LookupError(f"Activity not found: {', '.join(missing)}")
        ordered: list[PMActivity] = []
        for idx, uid in enumerate(unique_ids):
            row = by_id[uid]
            row.sort_order = (idx + 1) * 10
            ordered.append(row)
        await self.session.flush()
        return ordered

    async def bulk_create_tree(
        self,
        items: Sequence[Mapping[str, Any]],
        *,
        existing_active_by_code: Mapping[str, PMActivity],
    ) -> list[PMActivity]:
        """Insert a validated, topologically-ordered list of activities.

        Each item must provide ``code``, ``name``, and optional ``parent_code``
        (referencing either an already-active DB row or an earlier item in *items*).
        Assigns ``sort_order`` in steps of 10 per parent, continuing after any
        existing siblings.
        """
        max_stmt = select(PMActivity.parent_id, func.max(PMActivity.sort_order)).group_by(PMActivity.parent_id)
        next_order_by_parent: dict[uuid.UUID | None, int] = {}
        for existing_parent_id, max_sort in (await self.session.execute(max_stmt)).all():
            next_order_by_parent[existing_parent_id] = (int(max_sort) if max_sort is not None else 0) + 10

        resolved_by_code: dict[str, PMActivity] = dict(existing_active_by_code)
        created: list[PMActivity] = []
        for item in items:
            code = str(item["code"]).strip()
            name = str(item["name"]).strip()
            parent_code = item.get("parent_code")
            parent_id: uuid.UUID | None = None
            if parent_code is not None:
                parent_row = resolved_by_code.get(str(parent_code))
                if parent_row is None:
                    raise LookupError(f"Unknown parent activity code: {parent_code!r}")
                parent_id = parent_row.id

            sort_order = next_order_by_parent.get(parent_id, 10)
            next_order_by_parent[parent_id] = sort_order + 10

            row = PMActivity(
                code=code,
                name=name,
                parent_id=parent_id,
                sort_order=sort_order,
                is_active=True,
                replaced_by=None,
            )
            self.session.add(row)
            await self.session.flush()
            resolved_by_code[code] = row
            created.append(row)
        return created

    async def delete(self, activity_id: uuid.UUID) -> bool:
        """Delete an unreferenced activity row; refuses if any record uses it."""
        if await self.is_referenced(activity_id):
            raise ValueError("Cannot hard-delete an activity that is referenced by records; deactivate it instead")
        result = await self.session.execute(delete(PMActivity).where(PMActivity.id == activity_id))
        return bool(getattr(result, "rowcount", 0))


class AreaKindRepository:
    """Async repository for ``pm_area_kind`` (firm-wide measurement area kinds)."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def has_any(self) -> bool:
        """Return True iff at least one ``pm_area_kind`` row exists (active or inactive)."""
        stmt = select(PMAreaKind.id).limit(1)
        return (await self.session.execute(stmt)).scalar_one_or_none() is not None

    async def ensure_defaults(self) -> list[PMAreaKind]:
        """Idempotently seed the canonical firm area kinds (PostgreSQL + SQLite safe)."""
        bind = self.session.get_bind()
        dialect_name = bind.dialect.name if bind is not None else ""
        if dialect_name == "postgresql":
            values = [
                {
                    "id": uuid.uuid4(),
                    "code": str(item["code"]),
                    "name": str(item["name"]),
                    "name_en": str(item["name_en"]) if item.get("name_en") else None,
                    "sort_order": int(str(item["sort_order"])),
                    "is_active": True,
                    "is_default_rzp": bool(item["is_default_rzp"]),
                }
                for item in DEFAULT_AREA_KINDS
            ]
            stmt = pg_insert(PMAreaKind).values(values).on_conflict_do_nothing(index_elements=["code"])
            await self.session.execute(stmt)
            await self.session.flush()
            return await self.list_all()

        existing_codes = set((await self.session.execute(select(PMAreaKind.code))).scalars().all())
        for item in DEFAULT_AREA_KINDS:
            code = str(item["code"])
            if code in existing_codes:
                continue
            self.session.add(
                PMAreaKind(
                    code=code,
                    name=str(item["name"]),
                    name_en=str(item["name_en"]) if item.get("name_en") else None,
                    sort_order=int(str(item["sort_order"])),
                    is_active=True,
                    is_default_rzp=bool(item["is_default_rzp"]),
                )
            )
            existing_codes.add(code)
        await self.session.flush()
        return await self.list_all()

    async def create(
        self,
        *,
        code: str,
        name: str,
        name_en: str | None = None,
        sort_order: int = 0,
        is_active: bool = True,
        is_default_rzp: bool = False,
    ) -> PMAreaKind:
        """Create a new firm-wide area kind."""
        cleaned_code = code.strip()
        cleaned_name = name.strip()
        if not cleaned_code or not cleaned_name:
            raise ValueError("Area kind code and name must not be blank")
        if await self.get_by_code(cleaned_code) is not None:
            raise ValueError(f"Area kind code already exists: {cleaned_code!r}")
        if is_default_rzp:
            await self.session.execute(update(PMAreaKind).values(is_default_rzp=False))
        row = PMAreaKind(
            code=cleaned_code,
            name=cleaned_name,
            name_en=name_en.strip() if name_en else None,
            sort_order=sort_order,
            is_active=is_active,
            is_default_rzp=is_default_rzp,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def get(self, area_kind_id: uuid.UUID) -> PMAreaKind | None:
        return await self.session.get(PMAreaKind, area_kind_id)

    async def get_by_code(self, code: str) -> PMAreaKind | None:
        stmt = select(PMAreaKind).where(PMAreaKind.code == code.strip())
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_default_rzp(self) -> PMAreaKind | None:
        """Return the firm default RZP area kind (``is_default_rzp`` or ``rzp_with_basement``)."""
        stmt = (
            select(PMAreaKind)
            .where(PMAreaKind.is_default_rzp.is_(True))
            .order_by(PMAreaKind.sort_order, PMAreaKind.id)
            .limit(1)
        )
        row = (await self.session.execute(stmt)).scalar_one_or_none()
        if row is not None:
            return row
        return await self.get_by_code("rzp_with_basement")

    async def list_all(self, *, active_only: bool = False) -> list[PMAreaKind]:
        stmt = select(PMAreaKind)
        if active_only:
            stmt = stmt.where(PMAreaKind.is_active.is_(True))
        stmt = stmt.order_by(PMAreaKind.sort_order, PMAreaKind.code, PMAreaKind.id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def update(
        self,
        area_kind_id: uuid.UUID,
        *,
        code: str | None = None,
        name: str | None = None,
        name_en: str | None | Any = _UNSET,
        sort_order: int | None = None,
        is_active: bool | None = None,
        is_default_rzp: bool | None = None,
    ) -> PMAreaKind:
        row = await self.get(area_kind_id)
        if row is None:
            raise LookupError(f"Area kind not found: {area_kind_id}")
        if code is not None:
            cleaned_code = code.strip()
            if not cleaned_code:
                raise ValueError("Area kind code must not be blank")
            conflict = await self.get_by_code(cleaned_code)
            if conflict is not None and conflict.id != row.id:
                raise ValueError(f"Area kind code already exists: {cleaned_code!r}")
            row.code = cleaned_code
        if name is not None:
            cleaned_name = name.strip()
            if not cleaned_name:
                raise ValueError("Area kind name must not be blank")
            row.name = cleaned_name
        if name_en is not _UNSET:
            row.name_en = name_en.strip() if name_en else None
        if sort_order is not None:
            row.sort_order = sort_order
        if is_active is not None:
            row.is_active = is_active
        if is_default_rzp is not None:
            if is_default_rzp:
                await self.session.execute(
                    update(PMAreaKind).where(PMAreaKind.id != row.id).values(is_default_rzp=False)
                )
            row.is_default_rzp = is_default_rzp
        await self.session.flush()
        return row

    async def is_referenced(self, area_kind_id: uuid.UUID) -> bool:
        """Return True iff any project/reference area, setting, or basis references *area_kind_id*."""
        checks = (
            select(PMProjectArea.id).where(PMProjectArea.area_kind_id == area_kind_id).limit(1),
            select(PMReferenceArea.id).where(PMReferenceArea.area_kind_id == area_kind_id).limit(1),
            select(PMProjectSettings.id).where(PMProjectSettings.rzp_area_kind_id == area_kind_id).limit(1),
            select(PMReferenceProject.id).where(PMReferenceProject.rzp_area_kind_id == area_kind_id).limit(1),
        )
        for stmt in checks:
            if (await self.session.execute(stmt)).scalar_one_or_none() is not None:
                return True
        kind_str = str(area_kind_id)
        for ids_list in (await self.session.execute(select(PMBudgetLine.basis_area_kind_ids))).scalars().all():
            if ids_list and kind_str in ids_list:
                return True
        for ids_list in (await self.session.execute(select(PMReferenceRate.basis_area_kind_ids))).scalars().all():
            if ids_list and kind_str in ids_list:
                return True
        return False

    async def reorder(self, ordered_ids: Sequence[uuid.UUID]) -> list[PMAreaKind]:
        """Assign sequential ``sort_order`` values (10, 20, ...) to *ordered_ids*."""
        unique_ids = list(dict.fromkeys(ordered_ids))
        if len(unique_ids) != len(ordered_ids):
            raise ValueError("Duplicate area kind IDs in reorder list")
        stmt = select(PMAreaKind).where(PMAreaKind.id.in_(unique_ids))
        by_id = {row.id: row for row in (await self.session.execute(stmt)).scalars().all()}
        missing = [str(uid) for uid in unique_ids if uid not in by_id]
        if missing:
            raise LookupError(f"Area kind not found: {', '.join(missing)}")
        ordered: list[PMAreaKind] = []
        for idx, uid in enumerate(unique_ids):
            row = by_id[uid]
            row.sort_order = (idx + 1) * 10
            ordered.append(row)
        await self.session.flush()
        return ordered

    async def delete(self, area_kind_id: uuid.UUID) -> bool:
        """Delete an unreferenced area kind row; refuses if any record uses it."""
        if await self.is_referenced(area_kind_id):
            raise ValueError("Cannot hard-delete an area kind that is referenced by records; deactivate it instead")
        result = await self.session.execute(delete(PMAreaKind).where(PMAreaKind.id == area_kind_id))
        return bool(getattr(result, "rowcount", 0))


# ── Project areas & settings ────────────────────────────────────────────────


class ProjectAreaRepository:
    """Async repository for ``pm_project_area`` rows."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        *,
        project_id: uuid.UUID,
        area_kind_id: uuid.UUID,
        area_m2: Decimal,
        label: str = "",
    ) -> PMProjectArea:
        if area_m2 < 0:
            raise ValueError("area_m2 must be non-negative")
        row = PMProjectArea(
            project_id=project_id,
            area_kind_id=area_kind_id,
            label=label.strip(),
            area_m2=area_m2,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def get(self, area_id: uuid.UUID) -> PMProjectArea | None:
        return await self.session.get(PMProjectArea, area_id)

    async def list_for_project(self, project_id: uuid.UUID) -> list[PMProjectArea]:
        stmt = (
            select(PMProjectArea)
            .where(PMProjectArea.project_id == project_id)
            .order_by(PMProjectArea.created_at, PMProjectArea.id)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def totals_by_kind(self, project_id: uuid.UUID) -> dict[uuid.UUID, Decimal]:
        """Return summed ``area_m2`` per ``area_kind_id`` for *project_id*."""
        rows = await self.list_for_project(project_id)
        totals: dict[uuid.UUID, Decimal] = {}
        for row in rows:
            totals[row.area_kind_id] = totals.get(row.area_kind_id, Decimal("0")) + row.area_m2
        return totals

    async def sum_for_kinds(
        self,
        project_id: uuid.UUID,
        area_kind_ids: Sequence[uuid.UUID | str],
    ) -> Decimal:
        """Sum live ``area_m2`` across all matching ``area_kind_ids`` for *project_id*."""
        unique_ids = {_as_uuid(k) for k in area_kind_ids}
        if not unique_ids:
            return Decimal("0")
        totals = await self.totals_by_kind(project_id)
        return sum((totals.get(k, Decimal("0")) for k in unique_ids), Decimal("0"))

    async def update(
        self,
        area_id: uuid.UUID,
        *,
        area_kind_id: uuid.UUID | None = None,
        label: str | None = None,
        area_m2: Decimal | None = None,
    ) -> PMProjectArea:
        row = await self.get(area_id)
        if row is None:
            raise LookupError(f"Project area not found: {area_id}")
        if area_kind_id is not None:
            row.area_kind_id = area_kind_id
        if label is not None:
            row.label = label.strip()
        if area_m2 is not None:
            if area_m2 < 0:
                raise ValueError("area_m2 must be non-negative")
            row.area_m2 = area_m2
        await self.session.flush()
        return row

    async def delete(self, area_id: uuid.UUID) -> bool:
        result = await self.session.execute(delete(PMProjectArea).where(PMProjectArea.id == area_id))
        return bool(getattr(result, "rowcount", 0))


class ProjectSettingsRepository:
    """Async repository for ``pm_project_settings`` (1:1 per project)."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_for_project(self, project_id: uuid.UUID) -> PMProjectSettings | None:
        stmt = select(PMProjectSettings).where(PMProjectSettings.project_id == project_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def upsert(
        self,
        project_id: uuid.UUID,
        *,
        currency: str = "EUR",
        rzp_area_kind_id: uuid.UUID | None | Any = _UNSET,
        building_type_tag: str | None | Any = _UNSET,
        start_date: date | None | Any = _UNSET,
        end_date: date | None | Any = _UNSET,
        is_complete: bool | Any = _UNSET,
    ) -> PMProjectSettings:
        row = await self.get_for_project(project_id)
        norm_currency = currency.strip().upper()
        if row is None:
            row = PMProjectSettings(
                project_id=project_id,
                currency=norm_currency,
                rzp_area_kind_id=None if rzp_area_kind_id is _UNSET else rzp_area_kind_id,
                building_type_tag=None if building_type_tag is _UNSET else building_type_tag,
                start_date=None if start_date is _UNSET else start_date,
                end_date=None if end_date is _UNSET else end_date,
                is_complete=False if is_complete is _UNSET else bool(is_complete),
            )
            self.session.add(row)
        else:
            row.currency = norm_currency
            if rzp_area_kind_id is not _UNSET:
                row.rzp_area_kind_id = rzp_area_kind_id
            if building_type_tag is not _UNSET:
                row.building_type_tag = building_type_tag
            if start_date is not _UNSET:
                row.start_date = start_date
            if end_date is not _UNSET:
                row.end_date = end_date
            if is_complete is not _UNSET:
                row.is_complete = bool(is_complete)
        await self.session.flush()
        return row

    async def delete_for_project(self, project_id: uuid.UUID) -> bool:
        result = await self.session.execute(delete(PMProjectSettings).where(PMProjectSettings.project_id == project_id))
        return bool(getattr(result, "rowcount", 0))


# ── Budgets: pm_budget_version, pm_budget_line, pm_contingency ──────────────


class BudgetRepository:
    """Async repository for budget versions, budget lines, and contingencies."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_version(
        self,
        *,
        project_id: uuid.UUID,
        name: str,
        kind: str = "preliminary",
        status: str = "draft",
        created_from_version_id: uuid.UUID | None = None,
        created_from_reference_project_id: uuid.UUID | None = None,
    ) -> PMBudgetVersion:
        if created_from_version_id is not None and created_from_reference_project_id is not None:
            raise ValueError("Budget version may reference at most one source (version or reference project)")
        row = PMBudgetVersion(
            project_id=project_id,
            name=name.strip(),
            kind=kind,
            status=status,
            created_from_version_id=created_from_version_id,
            created_from_reference_project_id=created_from_reference_project_id,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def get_version(self, version_id: uuid.UUID) -> PMBudgetVersion | None:
        return await self.session.get(PMBudgetVersion, version_id)

    async def list_versions(
        self,
        project_id: uuid.UUID,
        *,
        status: str | None = None,
    ) -> list[PMBudgetVersion]:
        stmt = select(PMBudgetVersion).where(PMBudgetVersion.project_id == project_id)
        if status is not None:
            stmt = stmt.where(PMBudgetVersion.status == status)
        stmt = stmt.order_by(PMBudgetVersion.created_at, PMBudgetVersion.id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def update_version(
        self,
        version_id: uuid.UUID,
        *,
        name: str | None = None,
        kind: str | None = None,
    ) -> PMBudgetVersion:
        row = await self.get_version(version_id)
        if row is None:
            raise LookupError(f"Budget version not found: {version_id}")
        if name is not None:
            row.name = name.strip()
        if kind is not None:
            row.kind = kind
        await self.session.flush()
        return row

    async def delete_version(self, version_id: uuid.UUID) -> bool:
        result = await self.session.execute(delete(PMBudgetVersion).where(PMBudgetVersion.id == version_id))
        return bool(getattr(result, "rowcount", 0))

    async def create_line(
        self,
        *,
        version_id: uuid.UUID,
        activity_id: uuid.UUID,
        label: str = "",
        sort_order: int = 0,
        basis_type: str = "area_kinds",
        basis_area_kind_ids: Sequence[uuid.UUID | str] = (),
        basis_quantity: Decimal | None = None,
        basis_unit: str | None = None,
        rate: Decimal | None = None,
        typed_amount: Decimal | None = None,
        rate_source_type: str | None = None,
        rate_source_id: uuid.UUID | None = None,
        rate_source_label: str | None = None,
        source_rate: Decimal | None = None,
        note: str = "",
    ) -> PMBudgetLine:
        norm_area_ids = _dedupe_uuid_strs(basis_area_kind_ids) if basis_type == "area_kinds" else []
        if basis_type == "area_kinds" and not norm_area_ids:
            raise ValueError("basis_area_kind_ids must be non-empty for area_kinds basis")
        if basis_type == "quantity" and basis_quantity is None:
            raise ValueError("basis_quantity is required for quantity basis")
        row = PMBudgetLine(
            version_id=version_id,
            activity_id=activity_id,
            label=label.strip(),
            sort_order=sort_order,
            basis_type=basis_type,
            basis_area_kind_ids=norm_area_ids,
            basis_quantity=basis_quantity,
            basis_unit=basis_unit,
            basis_quantity_at_approval=None,
            rate=rate,
            typed_amount=typed_amount,
            rate_source_type=rate_source_type,
            rate_source_id=rate_source_id,
            rate_source_label=rate_source_label,
            source_rate=source_rate,
            note=note,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def get_line(self, line_id: uuid.UUID) -> PMBudgetLine | None:
        return await self.session.get(PMBudgetLine, line_id)

    async def list_lines(
        self,
        version_id: uuid.UUID,
        *,
        activity_id: uuid.UUID | None = None,
    ) -> list[PMBudgetLine]:
        stmt = select(PMBudgetLine).where(PMBudgetLine.version_id == version_id)
        if activity_id is not None:
            stmt = stmt.where(PMBudgetLine.activity_id == activity_id)
        stmt = stmt.order_by(PMBudgetLine.sort_order, PMBudgetLine.created_at, PMBudgetLine.id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_lines_with_activity(
        self,
        version_id: uuid.UUID,
        *,
        activity_id: uuid.UUID | None = None,
    ) -> list[tuple[PMBudgetLine, PMActivity]]:
        """List budget lines joined with their live ``PMActivity`` row so renames show immediately."""
        stmt = (
            select(PMBudgetLine, PMActivity)
            .join(PMActivity, PMBudgetLine.activity_id == PMActivity.id)
            .where(PMBudgetLine.version_id == version_id)
        )
        if activity_id is not None:
            stmt = stmt.where(PMBudgetLine.activity_id == activity_id)
        stmt = stmt.order_by(PMBudgetLine.sort_order, PMBudgetLine.created_at, PMBudgetLine.id)
        return [(line, activity) for line, activity in (await self.session.execute(stmt)).all()]

    async def update_line(
        self,
        line_id: uuid.UUID,
        *,
        activity_id: uuid.UUID | None = None,
        label: str | None = None,
        sort_order: int | None = None,
        basis_type: str | None = None,
        basis_area_kind_ids: Sequence[uuid.UUID | str] | None = None,
        basis_quantity: Decimal | None | Any = _UNSET,
        basis_unit: str | None | Any = _UNSET,
        rate: Decimal | None | Any = _UNSET,
        typed_amount: Decimal | None | Any = _UNSET,
        rate_source_type: str | None | Any = _UNSET,
        rate_source_id: uuid.UUID | None | Any = _UNSET,
        rate_source_label: str | None | Any = _UNSET,
        source_rate: Decimal | None | Any = _UNSET,
        note: str | None = None,
    ) -> PMBudgetLine:
        row = await self.get_line(line_id)
        if row is None:
            raise LookupError(f"Budget line not found: {line_id}")
        if activity_id is not None:
            row.activity_id = activity_id
        if label is not None:
            row.label = label.strip()
        if sort_order is not None:
            row.sort_order = sort_order
        if basis_type is not None:
            row.basis_type = basis_type
        if basis_area_kind_ids is not None:
            row.basis_area_kind_ids = _dedupe_uuid_strs(basis_area_kind_ids)
        if basis_quantity is not _UNSET:
            row.basis_quantity = basis_quantity
        if basis_unit is not _UNSET:
            row.basis_unit = basis_unit
        if rate is not _UNSET:
            row.rate = rate
        if typed_amount is not _UNSET:
            row.typed_amount = typed_amount
        if rate_source_type is not _UNSET:
            row.rate_source_type = rate_source_type
        if rate_source_id is not _UNSET:
            row.rate_source_id = rate_source_id
        if rate_source_label is not _UNSET:
            row.rate_source_label = rate_source_label
        if source_rate is not _UNSET:
            row.source_rate = source_rate
        if note is not None:
            row.note = note
        await self.session.flush()
        return row

    async def delete_line(self, line_id: uuid.UUID) -> bool:
        result = await self.session.execute(delete(PMBudgetLine).where(PMBudgetLine.id == line_id))
        return bool(getattr(result, "rowcount", 0))

    async def get_contingency(self, version_id: uuid.UUID) -> PMContingency | None:
        stmt = select(PMContingency).where(PMContingency.version_id == version_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def upsert_contingency(self, version_id: uuid.UUID, percentage: Decimal) -> PMContingency:
        if percentage < 0:
            raise ValueError("Contingency percentage must be non-negative")
        row = await self.get_contingency(version_id)
        if row is None:
            row = PMContingency(version_id=version_id, percentage=percentage)
            self.session.add(row)
        else:
            row.percentage = percentage
        await self.session.flush()
        return row

    async def delete_contingency(self, version_id: uuid.UUID) -> bool:
        result = await self.session.execute(delete(PMContingency).where(PMContingency.version_id == version_id))
        return bool(getattr(result, "rowcount", 0))


# ── Commercial records ──────────────────────────────────────────────────────


class CommercialRepository:
    """Async repository for commitments, allocations, variations, acts, invoices,
    payments, settlements, estimates, and activity code notes.
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # -- Commitments --

    async def create_commitment(
        self,
        *,
        project_id: uuid.UUID,
        kind: str = "contract",
        certification_mode: str = "acts",
        number: str = "",
        commitment_date: date | None = None,
        contragent_id: uuid.UUID | None = None,
        pm_role: str = "observer",
        value: Decimal = Decimal("0"),
        currency: str = "EUR",
        supersedes_id: uuid.UUID | None = None,
        status: str = "draft",
        document_id: uuid.UUID | None = None,
        payment_term_days: int = 30,
        description: str = "",
    ) -> PMCommitment:
        row = PMCommitment(
            project_id=project_id,
            kind=kind,
            certification_mode=certification_mode,
            number=number.strip(),
            commitment_date=commitment_date,
            contragent_id=contragent_id,
            pm_role=pm_role,
            value=value,
            currency=currency.strip().upper(),
            supersedes_id=supersedes_id,
            status=status,
            document_id=document_id,
            payment_term_days=payment_term_days,
            description=description,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def get_commitment(self, commitment_id: uuid.UUID) -> PMCommitment | None:
        return await self.session.get(PMCommitment, commitment_id)

    async def list_commitments(
        self,
        project_id: uuid.UUID,
        *,
        kind: str | None = None,
        status: str | None = None,
    ) -> list[PMCommitment]:
        stmt = select(PMCommitment).where(PMCommitment.project_id == project_id)
        if kind is not None:
            stmt = stmt.where(PMCommitment.kind == kind)
        if status is not None:
            stmt = stmt.where(PMCommitment.status == status)
        stmt = stmt.order_by(PMCommitment.created_at, PMCommitment.id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def update_commitment(self, commitment_id: uuid.UUID, **fields: Any) -> PMCommitment:
        row = await self.get_commitment(commitment_id)
        if row is None:
            raise LookupError(f"Commitment not found: {commitment_id}")
        for key, value in fields.items():
            if key == "currency" and value is not None:
                value = str(value).strip().upper()
            elif key == "number" and value is not None:
                value = str(value).strip()
            setattr(row, key, value)
        await self.session.flush()
        return row

    async def delete_commitment(self, commitment_id: uuid.UUID) -> bool:
        result = await self.session.execute(delete(PMCommitment).where(PMCommitment.id == commitment_id))
        return bool(getattr(result, "rowcount", 0))

    # -- Allocations --

    async def create_allocation(
        self,
        *,
        activity_id: uuid.UUID,
        commitment_id: uuid.UUID | None = None,
        act_id: uuid.UUID | None = None,
        invoice_id: uuid.UUID | None = None,
        payment_id: uuid.UUID | None = None,
        budget_line_id: uuid.UUID | None = None,
        amount: Decimal | None = None,
        percentage: Decimal | None = None,
    ) -> PMAllocation:
        targets = sum(1 for v in (commitment_id, act_id, invoice_id, payment_id) if v is not None)
        if targets != 1:
            raise ValueError("Allocation must target exactly one of commitment, act, invoice, or payment")
        if (amount is None) == (percentage is None):
            raise ValueError("Allocation must specify exactly one of amount or percentage")
        row = PMAllocation(
            commitment_id=commitment_id,
            act_id=act_id,
            invoice_id=invoice_id,
            payment_id=payment_id,
            activity_id=activity_id,
            budget_line_id=budget_line_id,
            amount=amount,
            percentage=percentage,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def get_allocation(self, allocation_id: uuid.UUID) -> PMAllocation | None:
        return await self.session.get(PMAllocation, allocation_id)

    async def list_allocations(
        self,
        *,
        commitment_id: uuid.UUID | None = None,
        act_id: uuid.UUID | None = None,
        invoice_id: uuid.UUID | None = None,
        payment_id: uuid.UUID | None = None,
        activity_id: uuid.UUID | None = None,
    ) -> list[PMAllocation]:
        stmt = select(PMAllocation)
        if commitment_id is not None:
            stmt = stmt.where(PMAllocation.commitment_id == commitment_id)
        if act_id is not None:
            stmt = stmt.where(PMAllocation.act_id == act_id)
        if invoice_id is not None:
            stmt = stmt.where(PMAllocation.invoice_id == invoice_id)
        if payment_id is not None:
            stmt = stmt.where(PMAllocation.payment_id == payment_id)
        if activity_id is not None:
            stmt = stmt.where(PMAllocation.activity_id == activity_id)
        stmt = stmt.order_by(PMAllocation.created_at, PMAllocation.id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def delete_allocation(self, allocation_id: uuid.UUID) -> bool:
        result = await self.session.execute(delete(PMAllocation).where(PMAllocation.id == allocation_id))
        return bool(getattr(result, "rowcount", 0))

    async def list_allocations_for_project(self, project_id: uuid.UUID) -> list[PMAllocation]:
        """Load every allocation belonging to a project's commitments, acts, invoices, or payments."""
        queries = (
            select(PMAllocation)
            .join(PMCommitment, PMAllocation.commitment_id == PMCommitment.id)
            .where(PMCommitment.project_id == project_id),
            select(PMAllocation)
            .join(PMAct, PMAllocation.act_id == PMAct.id)
            .join(PMCommitment, PMAct.commitment_id == PMCommitment.id)
            .where(PMCommitment.project_id == project_id),
            select(PMAllocation)
            .join(PMInvoice, PMAllocation.invoice_id == PMInvoice.id)
            .where(PMInvoice.project_id == project_id),
            select(PMAllocation)
            .join(PMPayment, PMAllocation.payment_id == PMPayment.id)
            .where(PMPayment.project_id == project_id),
        )
        seen: dict[uuid.UUID, PMAllocation] = {}
        for stmt in queries:
            for row in (await self.session.execute(stmt.order_by(PMAllocation.created_at, PMAllocation.id))).scalars():
                seen.setdefault(row.id, row)
        return list(seen.values())

    # -- Variations --

    async def create_variation(
        self,
        *,
        commitment_id: uuid.UUID,
        amount: Decimal,
        number: str = "",
        status: str = "pending",
        include_in_forecast: bool = False,
        description: str = "",
        document_id: uuid.UUID | None = None,
    ) -> PMVariation:
        row = PMVariation(
            commitment_id=commitment_id,
            number=number.strip(),
            amount=amount,
            status=status,
            include_in_forecast=include_in_forecast,
            description=description,
            document_id=document_id,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def get_variation(self, variation_id: uuid.UUID) -> PMVariation | None:
        return await self.session.get(PMVariation, variation_id)

    async def list_variations(self, commitment_id: uuid.UUID) -> list[PMVariation]:
        stmt = (
            select(PMVariation)
            .where(PMVariation.commitment_id == commitment_id)
            .order_by(PMVariation.created_at, PMVariation.id)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_variations_for_project(self, project_id: uuid.UUID) -> list[PMVariation]:
        """Load all variations on commitments belonging to *project_id* (portable JOIN)."""
        stmt = (
            select(PMVariation)
            .join(PMCommitment, PMVariation.commitment_id == PMCommitment.id)
            .where(PMCommitment.project_id == project_id)
            .order_by(PMVariation.created_at, PMVariation.id)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def update_variation(self, variation_id: uuid.UUID, **fields: Any) -> PMVariation:
        row = await self.get_variation(variation_id)
        if row is None:
            raise LookupError(f"Variation not found: {variation_id}")
        for key, value in fields.items():
            setattr(row, key, value)
        await self.session.flush()
        return row

    async def delete_variation(self, variation_id: uuid.UUID) -> bool:
        result = await self.session.execute(delete(PMVariation).where(PMVariation.id == variation_id))
        return bool(getattr(result, "rowcount", 0))

    # -- Acts (Act 19) --

    async def create_act(
        self,
        *,
        commitment_id: uuid.UUID,
        act_date: date,
        cumulative_value: Decimal,
        number: str = "",
        period_start: date | None = None,
        period_end: date | None = None,
        period_label: str | None = None,
        retention: Decimal = Decimal("0"),
        advance_recovery: Decimal = Decimal("0"),
        is_opening: bool = False,
        status: str = "draft",
        document_id: uuid.UUID | None = None,
    ) -> PMAct:
        row = PMAct(
            commitment_id=commitment_id,
            number=number.strip(),
            act_date=act_date,
            period_start=period_start,
            period_end=period_end,
            period_label=period_label,
            cumulative_value=cumulative_value,
            retention=retention,
            advance_recovery=advance_recovery,
            is_opening=is_opening,
            status=status,
            document_id=document_id,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def get_act(self, act_id: uuid.UUID) -> PMAct | None:
        return await self.session.get(PMAct, act_id)

    async def list_acts(
        self,
        commitment_id: uuid.UUID,
        *,
        status: str | None = None,
    ) -> list[PMAct]:
        stmt = select(PMAct).where(PMAct.commitment_id == commitment_id)
        if status is not None:
            stmt = stmt.where(PMAct.status == status)
        stmt = stmt.order_by(PMAct.act_date, PMAct.created_at, PMAct.id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_acts_for_project(self, project_id: uuid.UUID) -> list[PMAct]:
        """Load all acts on commitments belonging to *project_id* (portable JOIN)."""
        stmt = (
            select(PMAct)
            .join(PMCommitment, PMAct.commitment_id == PMCommitment.id)
            .where(PMCommitment.project_id == project_id)
            .order_by(PMAct.act_date, PMAct.created_at, PMAct.id)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def update_act(self, act_id: uuid.UUID, **fields: Any) -> PMAct:
        row = await self.get_act(act_id)
        if row is None:
            raise LookupError(f"Act not found: {act_id}")
        for key, value in fields.items():
            setattr(row, key, value)
        await self.session.flush()
        return row

    async def delete_act(self, act_id: uuid.UUID) -> bool:
        result = await self.session.execute(delete(PMAct).where(PMAct.id == act_id))
        return bool(getattr(result, "rowcount", 0))

    # -- Invoices --

    async def create_invoice(
        self,
        *,
        project_id: uuid.UUID,
        invoice_date: date,
        net: Decimal,
        vat: Decimal = Decimal("0"),
        commitment_id: uuid.UUID | None = None,
        act_id: uuid.UUID | None = None,
        number: str = "",
        issuer_id: uuid.UUID | None = None,
        recipient_id: uuid.UUID | None = None,
        currency: str = "EUR",
        is_credit_note: bool = False,
        is_opening: bool = False,
        status: str = "draft",
        document_id: uuid.UUID | None = None,
    ) -> PMInvoice:
        row = PMInvoice(
            project_id=project_id,
            commitment_id=commitment_id,
            act_id=act_id,
            number=number.strip(),
            invoice_date=invoice_date,
            issuer_id=issuer_id,
            recipient_id=recipient_id,
            net=net,
            vat=vat,
            currency=currency.strip().upper(),
            is_credit_note=is_credit_note,
            is_opening=is_opening,
            status=status,
            document_id=document_id,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def get_invoice(self, invoice_id: uuid.UUID) -> PMInvoice | None:
        return await self.session.get(PMInvoice, invoice_id)

    async def list_invoices(
        self,
        project_id: uuid.UUID,
        *,
        commitment_id: uuid.UUID | None = None,
        act_id: uuid.UUID | None = None,
        status: str | None = None,
    ) -> list[PMInvoice]:
        stmt = select(PMInvoice).where(PMInvoice.project_id == project_id)
        if commitment_id is not None:
            stmt = stmt.where(PMInvoice.commitment_id == commitment_id)
        if act_id is not None:
            stmt = stmt.where(PMInvoice.act_id == act_id)
        if status is not None:
            stmt = stmt.where(PMInvoice.status == status)
        stmt = stmt.order_by(PMInvoice.invoice_date, PMInvoice.created_at, PMInvoice.id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def update_invoice(self, invoice_id: uuid.UUID, **fields: Any) -> PMInvoice:
        row = await self.get_invoice(invoice_id)
        if row is None:
            raise LookupError(f"Invoice not found: {invoice_id}")
        for key, value in fields.items():
            if key == "currency" and value is not None:
                value = str(value).strip().upper()
            setattr(row, key, value)
        await self.session.flush()
        return row

    async def delete_invoice(self, invoice_id: uuid.UUID) -> bool:
        result = await self.session.execute(delete(PMInvoice).where(PMInvoice.id == invoice_id))
        return bool(getattr(result, "rowcount", 0))

    # -- Payments --

    async def create_payment(
        self,
        *,
        project_id: uuid.UUID,
        payment_date: date,
        gross: Decimal,
        commitment_id: uuid.UUID | None = None,
        contragent_id: uuid.UUID | None = None,
        net: Decimal | None = None,
        vat: Decimal | None = None,
        vat_treatment: str | None = None,
        typed_vat_rate: Decimal | None = None,
        currency: str = "EUR",
        is_advance: bool = False,
        is_opening: bool = False,
        status: str = "draft",
        document_id: uuid.UUID | None = None,
    ) -> PMPayment:
        row = PMPayment(
            project_id=project_id,
            commitment_id=commitment_id,
            contragent_id=contragent_id,
            payment_date=payment_date,
            gross=gross,
            net=net,
            vat=vat,
            vat_treatment=vat_treatment,
            typed_vat_rate=typed_vat_rate,
            currency=currency.strip().upper(),
            is_advance=is_advance,
            is_opening=is_opening,
            status=status,
            document_id=document_id,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def get_payment(self, payment_id: uuid.UUID) -> PMPayment | None:
        return await self.session.get(PMPayment, payment_id)

    async def list_payments(
        self,
        project_id: uuid.UUID,
        *,
        commitment_id: uuid.UUID | None = None,
        status: str | None = None,
    ) -> list[PMPayment]:
        stmt = select(PMPayment).where(PMPayment.project_id == project_id)
        if commitment_id is not None:
            stmt = stmt.where(PMPayment.commitment_id == commitment_id)
        if status is not None:
            stmt = stmt.where(PMPayment.status == status)
        stmt = stmt.order_by(PMPayment.payment_date, PMPayment.created_at, PMPayment.id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def update_payment(self, payment_id: uuid.UUID, **fields: Any) -> PMPayment:
        row = await self.get_payment(payment_id)
        if row is None:
            raise LookupError(f"Payment not found: {payment_id}")
        for key, value in fields.items():
            if key == "currency" and value is not None:
                value = str(value).strip().upper()
            setattr(row, key, value)
        await self.session.flush()
        return row

    async def delete_payment(self, payment_id: uuid.UUID) -> bool:
        result = await self.session.execute(delete(PMPayment).where(PMPayment.id == payment_id))
        return bool(getattr(result, "rowcount", 0))

    # -- Settlements --

    async def create_settlement(
        self,
        *,
        payment_id: uuid.UUID,
        amount: Decimal,
        act_id: uuid.UUID | None = None,
        invoice_id: uuid.UUID | None = None,
    ) -> PMSettlement:
        if (act_id is None) == (invoice_id is None):
            raise ValueError("Settlement must specify exactly one of act_id or invoice_id")
        row = PMSettlement(
            payment_id=payment_id,
            act_id=act_id,
            invoice_id=invoice_id,
            amount=amount,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def get_settlement(self, settlement_id: uuid.UUID) -> PMSettlement | None:
        return await self.session.get(PMSettlement, settlement_id)

    async def list_settlements(
        self,
        *,
        payment_id: uuid.UUID | None = None,
        act_id: uuid.UUID | None = None,
        invoice_id: uuid.UUID | None = None,
    ) -> list[PMSettlement]:
        stmt = select(PMSettlement)
        if payment_id is not None:
            stmt = stmt.where(PMSettlement.payment_id == payment_id)
        if act_id is not None:
            stmt = stmt.where(PMSettlement.act_id == act_id)
        if invoice_id is not None:
            stmt = stmt.where(PMSettlement.invoice_id == invoice_id)
        stmt = stmt.order_by(PMSettlement.created_at, PMSettlement.id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def delete_settlement(self, settlement_id: uuid.UUID) -> bool:
        result = await self.session.execute(delete(PMSettlement).where(PMSettlement.id == settlement_id))
        return bool(getattr(result, "rowcount", 0))

    async def list_settlements_for_project(self, project_id: uuid.UUID) -> list[PMSettlement]:
        """Load all settlements on payments belonging to *project_id* (portable JOIN)."""
        stmt = (
            select(PMSettlement)
            .join(PMPayment, PMSettlement.payment_id == PMPayment.id)
            .where(PMPayment.project_id == project_id)
            .order_by(PMSettlement.created_at, PMSettlement.id)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    # -- Estimates --

    async def create_estimate(
        self,
        *,
        project_id: uuid.UUID,
        activity_id: uuid.UUID,
        amount: Decimal,
        currency: str = "EUR",
        note: str = "",
    ) -> PMEstimate:
        row = PMEstimate(
            project_id=project_id,
            activity_id=activity_id,
            amount=amount,
            currency=currency.strip().upper(),
            note=note,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def get_estimate(self, estimate_id: uuid.UUID) -> PMEstimate | None:
        return await self.session.get(PMEstimate, estimate_id)

    async def list_estimates(
        self,
        project_id: uuid.UUID,
        *,
        activity_id: uuid.UUID | None = None,
    ) -> list[PMEstimate]:
        stmt = select(PMEstimate).where(PMEstimate.project_id == project_id)
        if activity_id is not None:
            stmt = stmt.where(PMEstimate.activity_id == activity_id)
        stmt = stmt.order_by(PMEstimate.created_at, PMEstimate.id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def update_estimate(self, estimate_id: uuid.UUID, **fields: Any) -> PMEstimate:
        row = await self.get_estimate(estimate_id)
        if row is None:
            raise LookupError(f"Estimate not found: {estimate_id}")
        for key, value in fields.items():
            if key == "currency" and value is not None:
                value = str(value).strip().upper()
            setattr(row, key, value)
        await self.session.flush()
        return row

    async def delete_estimate(self, estimate_id: uuid.UUID) -> bool:
        result = await self.session.execute(delete(PMEstimate).where(PMEstimate.id == estimate_id))
        return bool(getattr(result, "rowcount", 0))

    # -- Code notes --

    async def create_code_note(
        self,
        *,
        project_id: uuid.UUID,
        activity_id: uuid.UUID,
        text: str,
        author_id: uuid.UUID | None = None,
        noted_at: datetime | None = None,
    ) -> PMCodeNote:
        kwargs: dict[str, Any] = {
            "project_id": project_id,
            "activity_id": activity_id,
            "text": text,
            "author_id": author_id,
        }
        if noted_at is not None:
            kwargs["noted_at"] = noted_at
        row = PMCodeNote(**kwargs)
        self.session.add(row)
        await self.session.flush()
        return row

    async def get_code_note(self, note_id: uuid.UUID) -> PMCodeNote | None:
        return await self.session.get(PMCodeNote, note_id)

    async def list_code_notes(
        self,
        project_id: uuid.UUID,
        *,
        activity_id: uuid.UUID | None = None,
    ) -> list[PMCodeNote]:
        stmt = select(PMCodeNote).where(PMCodeNote.project_id == project_id)
        if activity_id is not None:
            stmt = stmt.where(PMCodeNote.activity_id == activity_id)
        stmt = stmt.order_by(PMCodeNote.noted_at, PMCodeNote.id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def delete_code_note(self, note_id: uuid.UUID) -> bool:
        result = await self.session.execute(delete(PMCodeNote).where(PMCodeNote.id == note_id))
        return bool(getattr(result, "rowcount", 0))


# ── Reference projects ──────────────────────────────────────────────────────


class ReferenceProjectRepository:
    """Async repository for ``pm_reference_project``, ``pm_reference_area`` and ``pm_reference_rate``."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_project(
        self,
        *,
        name: str,
        year: int | None = None,
        building_type_tag: str | None = None,
        rzp_area_kind_id: uuid.UUID | None = None,
        currency: str = "EUR",
        notes: str = "",
    ) -> PMReferenceProject:
        row = PMReferenceProject(
            name=name.strip(),
            year=year,
            building_type_tag=building_type_tag,
            rzp_area_kind_id=rzp_area_kind_id,
            currency=currency.strip().upper(),
            notes=notes,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def get_project(self, reference_project_id: uuid.UUID) -> PMReferenceProject | None:
        return await self.session.get(PMReferenceProject, reference_project_id)

    async def list_projects(self, *, building_type_tag: str | None = None) -> list[PMReferenceProject]:
        stmt = select(PMReferenceProject)
        if building_type_tag is not None:
            stmt = stmt.where(PMReferenceProject.building_type_tag == building_type_tag)
        stmt = stmt.order_by(PMReferenceProject.year.desc().nullslast(), PMReferenceProject.name, PMReferenceProject.id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def delete_project(self, reference_project_id: uuid.UUID) -> bool:
        result = await self.session.execute(
            delete(PMReferenceProject).where(PMReferenceProject.id == reference_project_id)
        )
        return bool(getattr(result, "rowcount", 0))

    async def upsert_area(
        self,
        *,
        reference_project_id: uuid.UUID,
        area_kind_id: uuid.UUID,
        area_m2: Decimal,
    ) -> PMReferenceArea:
        if area_m2 < 0:
            raise ValueError("area_m2 must be non-negative")
        stmt = select(PMReferenceArea).where(
            PMReferenceArea.reference_project_id == reference_project_id,
            PMReferenceArea.area_kind_id == area_kind_id,
        )
        row = (await self.session.execute(stmt)).scalar_one_or_none()
        if row is None:
            row = PMReferenceArea(
                reference_project_id=reference_project_id,
                area_kind_id=area_kind_id,
                area_m2=area_m2,
            )
            self.session.add(row)
        else:
            row.area_m2 = area_m2
        await self.session.flush()
        return row

    async def list_areas(self, reference_project_id: uuid.UUID) -> list[PMReferenceArea]:
        stmt = (
            select(PMReferenceArea)
            .where(PMReferenceArea.reference_project_id == reference_project_id)
            .order_by(PMReferenceArea.created_at, PMReferenceArea.id)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def delete_area(self, area_id: uuid.UUID) -> bool:
        result = await self.session.execute(delete(PMReferenceArea).where(PMReferenceArea.id == area_id))
        return bool(getattr(result, "rowcount", 0))

    async def create_rate(
        self,
        *,
        reference_project_id: uuid.UUID,
        activity_id: uuid.UUID,
        label: str = "",
        basis_type: str = "area_kinds",
        basis_area_kind_ids: Sequence[uuid.UUID | str] = (),
        basis_unit: str | None = None,
        rate: Decimal | None = None,
        amount: Decimal | None = None,
        currency: str = "EUR",
        note: str = "",
    ) -> PMReferenceRate:
        if rate is None and amount is None:
            raise ValueError("Reference rate must specify rate or amount")
        row = PMReferenceRate(
            reference_project_id=reference_project_id,
            activity_id=activity_id,
            label=label.strip(),
            basis_type=basis_type,
            basis_area_kind_ids=_dedupe_uuid_strs(basis_area_kind_ids) if basis_type == "area_kinds" else [],
            basis_unit=basis_unit,
            rate=rate,
            amount=amount,
            currency=currency.strip().upper(),
            note=note,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def get_rate(self, rate_id: uuid.UUID) -> PMReferenceRate | None:
        return await self.session.get(PMReferenceRate, rate_id)

    async def list_rates(
        self,
        reference_project_id: uuid.UUID,
        *,
        activity_id: uuid.UUID | None = None,
    ) -> list[PMReferenceRate]:
        stmt = select(PMReferenceRate).where(PMReferenceRate.reference_project_id == reference_project_id)
        if activity_id is not None:
            stmt = stmt.where(PMReferenceRate.activity_id == activity_id)
        stmt = stmt.order_by(PMReferenceRate.created_at, PMReferenceRate.id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def delete_rate(self, rate_id: uuid.UUID) -> bool:
        result = await self.session.execute(delete(PMReferenceRate).where(PMReferenceRate.id == rate_id))
        return bool(getattr(result, "rowcount", 0))


# ── Contragent EIK index ────────────────────────────────────────────────────


class ContragentEIKRepository:
    """Async repository for ``pm_contragent_eik`` (normalised unique Bulgarian EIK index)."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def register(self, *, raw_eik: str, contact_id: uuid.UUID) -> PMContragentEIK:
        """Validate, normalise, and index a Bulgarian EIK against *contact_id*.

        Raises :class:`ValueError` if the EIK fails shape/checksum validation
        or is already registered to a different contact. Re-registering the
        same EIK to the same contact is idempotent.
        """
        normalised = validate_and_normalise_eik(raw_eik)
        existing = await self._get_by_normalised(normalised)
        if existing is not None:
            if existing.contact_id == contact_id:
                return existing
            raise ValueError(f"EIK {normalised} is already registered to another contragent")
        row = PMContragentEIK(eik=normalised, contact_id=contact_id)
        self.session.add(row)
        await self.session.flush()
        return row

    async def _get_by_normalised(self, normalised_eik: str) -> PMContragentEIK | None:
        stmt = select(PMContragentEIK).where(PMContragentEIK.eik == normalised_eik)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get(self, record_id: uuid.UUID) -> PMContragentEIK | None:
        return await self.session.get(PMContragentEIK, record_id)

    async def resolve_by_eik(self, raw_eik: str) -> PMContragentEIK | None:
        """Validate & normalise *raw_eik* and look up its contragent mapping.

        Raises :class:`ValueError` if *raw_eik* has an invalid shape or bad checksum.
        """
        normalised = validate_and_normalise_eik(raw_eik)
        return await self._get_by_normalised(normalised)

    async def list_for_contact(self, contact_id: uuid.UUID) -> list[PMContragentEIK]:
        stmt = select(PMContragentEIK).where(PMContragentEIK.contact_id == contact_id).order_by(PMContragentEIK.eik)
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_all(self) -> list[PMContragentEIK]:
        stmt = select(PMContragentEIK).order_by(PMContragentEIK.eik)
        return list((await self.session.execute(stmt)).scalars().all())

    async def delete(self, record_id: uuid.UUID) -> bool:
        result = await self.session.execute(delete(PMContragentEIK).where(PMContragentEIK.id == record_id))
        return bool(getattr(result, "rowcount", 0))
