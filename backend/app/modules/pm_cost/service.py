"""Business logic and permission helpers for PM Cost.

Contains:
- T03a financials access guards (:func:`can_see_financials`, :func:`require_financials`,
  :func:`financials_project_ids`, :func:`user_has_any_financials`,
  :class:`MemberFinancialsService`).
- T04a domain rules:
  - Pure payment net/VAT derivation (:func:`derive_payment_net_and_vat`, budget rules 6.1).
  - :class:`CostCatalogueService` (activities rename/split, area kinds, contragent EIK index).
  - :class:`BudgetVersionService` (project areas/settings, budget version approval snapshot,
    draft live-area following, recalculate-from-current-areas).
  - :class:`CommercialRecordsService` (commitments, acts, invoices, payments + confirm,
    settlements, allocations, variations, estimates, code notes).
  - :class:`ReferenceProjectService` (reference projects, areas, rates).

Hard rule R2: nothing in ``pm_cost`` calls ``finance`` posting or writes to any
``oe_finance_*`` table. Module boundaries (CORE.md section 5): never imports
``pm_archive`` or ``pm_intake``.
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Role, _resolve_role
from app.database import _utcnow
from app.modules.contacts.models import Contact
from app.modules.pm_cost.calc import (
    ActInput,
    ActivityInput,
    AllocationInput,
    AreaKindInput,
    BudgetLineInput,
    BudgetVersionInput,
    CommitmentInput,
    ContingencyInput,
    EstimateInput,
    InvoiceInput,
    InvoiceSettlementShare,
    PaymentDerivationError,
    PaymentInput,
    PortfolioCalculationResult,
    ProjectAreaInput,
    ProjectCalcInput,
    ProjectCalculationResult,
    SettlementInput,
    VariationInput,
    aggregate_portfolio,
    derive_payment_net_and_vat,
)
from app.modules.pm_cost.calc import calculate_project as run_project_calculation
from app.modules.pm_cost.models import (
    PMAct,
    PMActivity,
    PMAreaKind,
    PMBudgetLine,
    PMBudgetVersion,
    PMContingency,
    PMContragentEIK,
    PMInvoice,
    PMMemberFinancials,
    PMPayment,
    PMProjectArea,
    PMProjectSettings,
    PMReferenceArea,
    PMReferenceProject,
    PMReferenceRate,
)
from app.modules.pm_cost.repository import (
    _UNSET,
    ActivityRepository,
    AreaKindRepository,
    BudgetRepository,
    CommercialRepository,
    ContragentEIKRepository,
    MemberFinancialsRepository,
    ProjectAreaRepository,
    ProjectSettingsRepository,
    ReferenceProjectRepository,
    validate_and_normalise_eik,
)
from app.modules.projects.access import membership_exists, project_access
from app.modules.projects.models import Project
from app.modules.users.models import User


def resolve_line_basis_quantity(
    line: PMBudgetLine,
    version: PMBudgetVersion,
    live_area_totals_by_kind: Mapping[uuid.UUID, Decimal],
) -> Decimal:
    """Return the effective basis quantity for a budget line.

    Approved versions always use ``line.basis_quantity_at_approval`` frozen at
    approval time. Draft versions follow the project's live area totals.
    """
    if version.status == "approved" and line.basis_quantity_at_approval is not None:
        return line.basis_quantity_at_approval
    if line.basis_type == "area_kinds":
        total = Decimal("0")
        for raw_id in line.basis_area_kind_ids or ():
            kind_uuid = uuid.UUID(str(raw_id))
            total += live_area_totals_by_kind.get(kind_uuid, Decimal("0"))
        return total
    return line.basis_quantity if line.basis_quantity is not None else Decimal("0")


def resolve_version_rzp_area(
    version: PMBudgetVersion,
    *,
    rzp_area_kind_id: uuid.UUID | None,
    live_area_totals_by_kind: Mapping[uuid.UUID, Decimal],
) -> Decimal | None:
    """Return the effective RZP area for a budget version.

    Approved versions always use ``version.rzp_area_at_approval``. Draft
    versions follow the project's live RZP area entry.
    """
    if version.status == "approved":
        return version.rzp_area_at_approval
    if rzp_area_kind_id is None:
        return None
    return live_area_totals_by_kind.get(rzp_area_kind_id, Decimal("0"))


# ── T03a: Financials access helpers ─────────────────────────────────────────


def _extract_uuid(value: object) -> uuid.UUID | None:
    if isinstance(value, uuid.UUID):
        return value
    if value is None:
        return None
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError, AttributeError):
        return None


def _extract_project_id(project: Any) -> uuid.UUID | None:
    if isinstance(project, uuid.UUID | str):
        return _extract_uuid(project)
    return _extract_uuid(getattr(project, "id", None))


def _extract_user_id_and_role(user: Any) -> tuple[uuid.UUID | None, str | None, bool]:
    """Return ``(user_id, role_or_none, is_active_ok)`` without hitting the DB.

    ``role_or_none`` is ``None`` when only a bare ID was passed, signalling the
    caller to read the live ``User`` row from the database.
    """
    if user is None:
        return None, None, False
    if isinstance(user, uuid.UUID | str):
        return _extract_uuid(user), None, True
    if isinstance(user, Mapping):
        uid = _extract_uuid(user.get("sub") or user.get("id") or user.get("user_id"))
        raw_role = user.get("role")
        role_str = str(raw_role) if raw_role is not None else ""
        return uid, role_str, True
    # ORM User or duck-typed user object
    uid = _extract_uuid(getattr(user, "id", None))
    is_active = bool(getattr(user, "is_active", True)) and getattr(user, "deleted_at", None) is None
    raw_role = getattr(user, "role", None)
    role_str = str(raw_role) if raw_role is not None else ""
    return uid, role_str, is_active


async def _resolve_user_admin_and_active(
    session: AsyncSession,
    user: Any,
) -> tuple[uuid.UUID | None, bool, bool]:
    """Return ``(user_id, is_active, is_admin)``."""
    uid, role_str, active_ok = _extract_user_id_and_role(user)
    if uid is None or not active_ok:
        return None, False, False

    if role_str is None:
        db_user = await session.get(User, uid)
        if db_user is None or not db_user.is_active or db_user.deleted_at is not None:
            return uid, False, False
        role_str = str(db_user.role or "")

    return uid, True, _resolve_role(role_str) == Role.ADMIN


async def _can_see_financials_with_session(
    session: AsyncSession,
    user: Any,
    project: Any,
) -> bool:
    pid = _extract_project_id(project)
    if pid is None:
        return False

    uid, is_active, is_admin = await _resolve_user_admin_and_active(session, user)
    if uid is None or not is_active:
        return False
    if is_admin:
        return True

    access = (await project_access(session, [pid], uid)).get(pid)
    if access is None or access.is_archived:
        return False
    if not (access.is_owned_by(str(uid)) or access.is_member):
        return False

    return await MemberFinancialsRepository(session).has_grant(pid, uid)


async def can_see_financials(
    user: Any,
    project: Any,
    *,
    session: AsyncSession | None = None,
) -> bool:
    """Return True iff *user* is allowed to view financial data for *project*.

    Rules:
    - Active administrators always have access.
    - Non-admin users must be an active member (or owner) of a live
      (non-archived) project AND hold an explicit row in
      ``pm_member_financials`` for that project.
    - Accepts a ``User`` ORM model, a DB-rehydrated JWT payload dict, or a user
      UUID/string; *project* may be a ``Project`` ORM model or a UUID/string.
    - When *session* is omitted, opens a short-lived read session from
      ``async_session_factory``. Pass the request's active ``AsyncSession``
      when checking inside an uncommitted transaction.
    """
    if session is not None:
        return await _can_see_financials_with_session(session, user, project)

    from app.database import async_session_factory

    async with async_session_factory() as own_session:
        return await _can_see_financials_with_session(own_session, user, project)


async def require_financials(
    user: Any,
    project: Any,
    *,
    session: AsyncSession | None = None,
) -> None:
    """Raise HTTP 403 unless :func:`can_see_financials` is True."""
    if not await can_see_financials(user, project, session=session):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Financials permission required for this project",
        )


async def financials_project_ids(
    session: AsyncSession,
    user: Any,
) -> set[uuid.UUID] | None:
    """Live project IDs where *user* may see financials, or ``None`` for admins."""
    uid, is_active, is_admin = await _resolve_user_admin_and_active(session, user)
    if uid is None or not is_active:
        return set()
    if is_admin:
        return None

    stmt = (
        select(Project.id)
        .join(PMMemberFinancials, PMMemberFinancials.project_id == Project.id)
        .where(
            PMMemberFinancials.user_id == uid,
            Project.status != "archived",
            (Project.owner_id == uid) | membership_exists(Project.__table__.c.id, uid),
        )
    )
    rows = (await session.execute(stmt)).scalars().all()
    return {r if isinstance(r, uuid.UUID) else uuid.UUID(str(r)) for r in rows}


async def user_has_any_financials(session: AsyncSession, user: Any) -> bool:
    """Return True if *user* is an admin or holds financials on at least one live project."""
    allowed = await financials_project_ids(session, user)
    return allowed is None or bool(allowed)


class MemberFinancialsService:
    """Manage per-project financials permission grants."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = MemberFinancialsRepository(session)

    async def list_grants(self, project_id: uuid.UUID) -> list[PMMemberFinancials]:
        """List all financials grants on a live project."""
        project = await self.session.get(Project, project_id)
        if project is None or project.status == "archived":
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
        return await self.repo.list_for_project(project_id)

    async def grant(
        self,
        project_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        granted_by: uuid.UUID | None,
    ) -> PMMemberFinancials:
        """Grant financials permission on *project_id* to a project member."""
        access = (await project_access(self.session, [project_id], user_id)).get(project_id)
        if access is None or access.is_archived:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

        target_user = await self.session.get(User, user_id)
        if target_user is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
        if not target_user.is_active or target_user.deleted_at is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot grant financials to an inactive user",
            )

        if not (access.is_owned_by(str(user_id)) or access.is_member):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User must be a member of the project before granting financials permission",
            )

        return await self.repo.grant(project_id, user_id, granted_by)

    async def revoke(self, project_id: uuid.UUID, user_id: uuid.UUID) -> None:
        """Revoke financials permission on *project_id* from *user_id*."""
        project = await self.session.get(Project, project_id)
        if project is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
        deleted = await self.repo.revoke(project_id, user_id)
        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Financials permission grant not found",
            )


# ── T04b: Tab-separated activity paste parser ───────────────────────────────


def parse_activity_paste_text(text: str, *, has_header: bool = False) -> list[dict[str, Any]]:
    """Parse tab-separated activity text (2 or 3 columns: code, name, optional parent code).

    Blank lines are ignored. Malformed lines (fewer than 2 or more than 3
    non-empty columns) are preserved with flags so the preview holds them for
    correction rather than silently dropping them.
    """
    rows: list[dict[str, Any]] = []
    skipped_header = False
    for line_num, raw_line in enumerate(text.splitlines(), start=1):
        if not raw_line.strip():
            continue
        if has_header and not skipped_header:
            skipped_header = True
            continue
        parts = [cell.strip() for cell in raw_line.split("\t")]
        # Spreadsheets often copy trailing empty tabs; ignore empty cells past col 3.
        while len(parts) > 3 and parts[-1] == "":
            parts.pop()
        code = parts[0] if len(parts) >= 1 else ""
        name = parts[1] if len(parts) >= 2 else ""
        parent_code = parts[2] if len(parts) >= 3 and parts[2] != "" else None
        rows.append(
            {
                "row_index": line_num,
                "code": code,
                "name": name,
                "parent_code": parent_code,
                "too_few_columns": len(parts) < 2,
                "too_many_columns": len(parts) > 3,
            }
        )
    return rows


# ── T04a/T04b: Catalogues & EIK index service ───────────────────────────────


class CostCatalogueService:
    """Manage firm-wide activities, area kinds, and the contragent EIK index."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.activities = ActivityRepository(session)
        self.area_kinds = AreaKindRepository(session)
        self.eiks = ContragentEIKRepository(session)

    async def create_activity(
        self,
        *,
        code: str,
        name: str,
        parent_id: uuid.UUID | None = None,
        sort_order: int = 0,
        is_active: bool = True,
    ) -> PMActivity:
        try:
            return await self.activities.create(
                code=code,
                name=name,
                parent_id=parent_id,
                sort_order=sort_order,
                is_active=is_active,
            )
        except LookupError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    async def list_activities(self, *, active_only: bool = False) -> list[PMActivity]:
        return await self.activities.list_all(active_only=active_only)

    async def rename_activity(
        self,
        activity_id: uuid.UUID,
        *,
        code: str | None = None,
        name: str | None = None,
        parent_id: uuid.UUID | None | Any = _UNSET,
        sort_order: int | None = None,
        is_active: bool | None = None,
    ) -> PMActivity:
        try:
            return await self.activities.rename(
                activity_id,
                code=code,
                name=name,
                parent_id=parent_id,
                sort_order=sort_order,
                is_active=is_active,
            )
        except LookupError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    async def split_activity(
        self,
        activity_id: uuid.UUID,
        targets: Sequence[Mapping[str, Any]],
    ) -> tuple[PMActivity, list[PMActivity]]:
        try:
            return await self.activities.split(activity_id, targets)
        except LookupError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    async def reorder_activities(self, ordered_ids: Sequence[uuid.UUID]) -> list[PMActivity]:
        try:
            return await self.activities.reorder(ordered_ids)
        except LookupError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    async def preview_activity_paste(
        self,
        *,
        text: str | None = None,
        rows: Sequence[Mapping[str, Any]] | None = None,
        has_header: bool = False,
    ) -> dict[str, Any]:
        """Validate a pasted activity catalogue without saving.

        Flags codes duplicated within the pasted text, codes clashing with an
        active saved activity, unknown parent codes, parent cycles, and blank or
        malformed columns. Every row is returned and held for correction; no row
        is dropped.
        """
        if (text is None) == (rows is None):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Specify exactly one of text or rows",
            )

        if text is not None:
            parsed = parse_activity_paste_text(text, has_header=has_header)
        else:
            parsed = []
            for idx, item in enumerate(rows or (), start=1):
                raw_parent = item.get("parent_code")
                p_clean = str(raw_parent).strip() if raw_parent is not None else ""
                parsed.append(
                    {
                        "row_index": int(item["row_index"]) if item.get("row_index") is not None else idx,
                        "code": str(item.get("code") or "").strip(),
                        "name": str(item.get("name") or "").strip(),
                        "parent_code": p_clean or None,
                        "too_few_columns": False,
                        "too_many_columns": False,
                    }
                )

        active_rows = await self.activities.list_all(active_only=True)
        active_by_code: dict[str, PMActivity] = {row.code: row for row in active_rows}
        active_by_id: dict[uuid.UUID, PMActivity] = {row.id: row for row in active_rows}

        code_counts = Counter(item["code"] for item in parsed if item["code"])
        duplicate_codes = {code for code, count in code_counts.items() if count > 1}
        pasted_parent_by_code: dict[str, str | None] = {
            item["code"]: item["parent_code"] for item in parsed if item["code"] and item["code"] not in duplicate_codes
        }

        def _has_cycle(start_code: str) -> bool:
            seen: set[str] = {start_code}
            cur = pasted_parent_by_code.get(start_code)
            while cur is not None:
                if cur in seen:
                    return True
                seen.add(cur)
                if cur in pasted_parent_by_code:
                    cur = pasted_parent_by_code[cur]
                else:
                    return False
            return False

        def _compute_depth(code: str, parent_code: str | None) -> int:
            if not parent_code:
                return 0
            depth = 0
            seen_codes: set[str] = {code} if code else set()
            cur_code: str | None = parent_code
            while cur_code is not None:
                if cur_code in seen_codes:
                    return 0
                seen_codes.add(cur_code)
                if cur_code in pasted_parent_by_code:
                    depth += 1
                    cur_code = pasted_parent_by_code[cur_code]
                elif cur_code in active_by_code:
                    depth += 1
                    cur_id = active_by_code[cur_code].parent_id
                    seen_ids: set[uuid.UUID] = {active_by_code[cur_code].id}
                    while cur_id is not None and cur_id not in seen_ids:
                        seen_ids.add(cur_id)
                        parent_obj = active_by_id.get(cur_id)
                        if parent_obj is None:
                            break
                        depth += 1
                        cur_id = parent_obj.parent_id
                    break
                else:
                    return 0
            return depth

        preview_rows: list[dict[str, Any]] = []
        valid_count = 0
        error_count = 0
        for item in parsed:
            code = item["code"]
            name = item["name"]
            parent_code = item["parent_code"]
            issues: list[dict[str, Any]] = []

            if item["too_few_columns"]:
                issues.append(
                    {
                        "kind": "invalid_columns",
                        "message": "Expected 2 or 3 tab-separated columns (code, name, optional parent code)",
                        "related_code": None,
                    }
                )
            if item["too_many_columns"]:
                issues.append(
                    {
                        "kind": "invalid_columns",
                        "message": "Too many tab-separated columns; expected 2 or 3",
                        "related_code": None,
                    }
                )
            if not code:
                issues.append(
                    {
                        "kind": "blank_code",
                        "message": "Activity code is required",
                        "related_code": None,
                    }
                )
            if not name:
                issues.append(
                    {
                        "kind": "blank_name",
                        "message": "Activity name is required",
                        "related_code": None,
                    }
                )
            if code and code in duplicate_codes:
                issues.append(
                    {
                        "kind": "duplicate_in_paste",
                        "message": f"Duplicate activity code in pasted text: {code}",
                        "related_code": code,
                    }
                )
            if code and code in active_by_code:
                issues.append(
                    {
                        "kind": "exists_active",
                        "message": f"Active activity code already exists: {code}",
                        "related_code": code,
                    }
                )
            if parent_code is not None:
                if code and parent_code == code:
                    issues.append(
                        {
                            "kind": "parent_cycle",
                            "message": f"Activity {code} cannot be its own parent",
                            "related_code": parent_code,
                        }
                    )
                elif parent_code in duplicate_codes:
                    issues.append(
                        {
                            "kind": "parent_has_error",
                            "message": f"Parent code {parent_code} is duplicated in pasted text",
                            "related_code": parent_code,
                        }
                    )
                elif parent_code not in pasted_parent_by_code and parent_code not in active_by_code:
                    issues.append(
                        {
                            "kind": "unknown_parent",
                            "message": f"Unknown parent code: {parent_code}",
                            "related_code": parent_code,
                        }
                    )
                elif code and code not in duplicate_codes and _has_cycle(code):
                    issues.append(
                        {
                            "kind": "parent_cycle",
                            "message": f"Circular parent hierarchy involving {code}",
                            "related_code": parent_code,
                        }
                    )

            is_valid = len(issues) == 0
            if is_valid:
                valid_count += 1
            else:
                error_count += 1

            preview_rows.append(
                {
                    "row_index": item["row_index"],
                    "code": code,
                    "name": name,
                    "parent_code": parent_code,
                    "depth": _compute_depth(code, parent_code),
                    "valid": is_valid,
                    "issues": issues,
                }
            )

        return {
            "rows": preview_rows,
            "total_rows": len(preview_rows),
            "valid_count": valid_count,
            "error_count": error_count,
            "can_commit": len(preview_rows) > 0 and error_count == 0,
        }

    async def commit_activity_paste(
        self,
        *,
        text: str | None = None,
        rows: Sequence[Mapping[str, Any]] | None = None,
        has_header: bool = False,
    ) -> list[PMActivity]:
        """Validate and commit a pasted activity tree atomically.

        Refuses with HTTP 422 if any row has validation issues so duplicates and
        unknown parents are held for correction and never dropped.
        """
        preview = await self.preview_activity_paste(text=text, rows=rows, has_header=has_header)
        if preview["total_rows"] == 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={"message": "No activity rows to import", "error_count": 0, "rows": []},
            )
        if preview["error_count"] > 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "message": (
                        f"Cannot commit pasted activities: {preview['error_count']} row(s) held for correction"
                    ),
                    "error_count": preview["error_count"],
                    "rows": preview["rows"],
                },
            )

        active_rows = await self.activities.list_all(active_only=True)
        active_by_code: dict[str, PMActivity] = {row.code: row for row in active_rows}

        # Topological ordering: parents before children while preserving pasted order among siblings.
        resolved_codes: set[str] = set(active_by_code.keys())
        remaining = list(preview["rows"])
        ordered: list[dict[str, Any]] = []
        while remaining:
            next_remaining: list[dict[str, Any]] = []
            progressed = False
            for row in remaining:
                p_code = row["parent_code"]
                if p_code is None or p_code in resolved_codes:
                    ordered.append(row)
                    resolved_codes.add(row["code"])
                    progressed = True
                else:
                    next_remaining.append(row)
            if not progressed:  # pragma: no cover - cycles/unknowns already blocked above
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Unresolvable parent hierarchy in pasted activities",
                )
            remaining = next_remaining

        return await self.activities.bulk_create_tree(ordered, existing_active_by_code=active_by_code)

    async def ensure_default_area_kinds(self) -> list[PMAreaKind]:
        return await self.area_kinds.ensure_defaults()

    async def create_area_kind(
        self,
        *,
        code: str,
        name: str,
        name_en: str | None = None,
        sort_order: int = 0,
        is_active: bool = True,
        is_default_rzp: bool = False,
    ) -> PMAreaKind:
        try:
            return await self.area_kinds.create(
                code=code,
                name=name,
                name_en=name_en,
                sort_order=sort_order,
                is_active=is_active,
                is_default_rzp=is_default_rzp,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    async def list_area_kinds(self, *, active_only: bool = False) -> list[PMAreaKind]:
        """List firm area kinds, seeding the 8 defaults idempotently if the table is empty."""
        if not await self.area_kinds.has_any():
            await self.area_kinds.ensure_defaults()
        return await self.area_kinds.list_all(active_only=active_only)

    async def update_area_kind(self, area_kind_id: uuid.UUID, **fields: Any) -> PMAreaKind:
        try:
            return await self.area_kinds.update(area_kind_id, **fields)
        except LookupError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    async def reorder_area_kinds(self, ordered_ids: Sequence[uuid.UUID]) -> list[PMAreaKind]:
        try:
            return await self.area_kinds.reorder(ordered_ids)
        except LookupError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    async def register_contragent_eik(self, *, raw_eik: str, contact_id: uuid.UUID) -> PMContragentEIK:
        contact = await self.session.get(Contact, contact_id)
        if contact is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found")
        try:
            validate_and_normalise_eik(raw_eik)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
        try:
            return await self.eiks.register(raw_eik=raw_eik, contact_id=contact_id)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    async def resolve_contragent_eik(self, raw_eik: str) -> PMContragentEIK:
        try:
            row = await self.eiks.resolve_by_eik(raw_eik)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contragent EIK not found")
        return row


# ── T04a: Project areas, settings & budget versions service ─────────────────


class BudgetVersionService:
    """Manage project areas, project settings, budget versions, lines, and approval snapshots."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.areas = ProjectAreaRepository(session)
        self.settings = ProjectSettingsRepository(session)
        self.area_kinds = AreaKindRepository(session)
        self.budgets = BudgetRepository(session)

    async def _require_project(self, project_id: uuid.UUID) -> Project:
        project = await self.session.get(Project, project_id)
        if project is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
        return project

    async def get_settings(self, project_id: uuid.UUID) -> PMProjectSettings | None:
        await self._require_project(project_id)
        return await self.settings.get_for_project(project_id)

    async def upsert_settings(self, project_id: uuid.UUID, **fields: Any) -> PMProjectSettings:
        await self._require_project(project_id)
        rzp_kind_id = fields.get("rzp_area_kind_id")
        if rzp_kind_id is not None and await self.area_kinds.get(rzp_kind_id) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="RZP area kind not found")
        return await self.settings.upsert(project_id, **fields)

    async def create_area(
        self,
        *,
        project_id: uuid.UUID,
        area_kind_id: uuid.UUID,
        area_m2: Decimal,
        label: str = "",
    ) -> PMProjectArea:
        await self._require_project(project_id)
        if await self.area_kinds.get(area_kind_id) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Area kind not found")
        try:
            return await self.areas.create(
                project_id=project_id,
                area_kind_id=area_kind_id,
                area_m2=area_m2,
                label=label,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    async def list_areas(self, project_id: uuid.UUID) -> list[PMProjectArea]:
        await self._require_project(project_id)
        return await self.areas.list_for_project(project_id)

    async def update_area(
        self,
        project_id: uuid.UUID,
        area_id: uuid.UUID,
        *,
        area_kind_id: uuid.UUID | None = None,
        label: str | None = None,
        area_m2: Decimal | None = None,
    ) -> PMProjectArea:
        row = await self.areas.get(area_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project area not found")
        if area_kind_id is not None and await self.area_kinds.get(area_kind_id) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Area kind not found")
        try:
            return await self.areas.update(area_id, area_kind_id=area_kind_id, label=label, area_m2=area_m2)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    async def delete_area(self, project_id: uuid.UUID, area_id: uuid.UUID) -> None:
        row = await self.areas.get(area_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project area not found")
        await self.areas.delete(area_id)

    async def create_version(
        self,
        *,
        project_id: uuid.UUID,
        name: str,
        kind: str = "preliminary",
        created_from_version_id: uuid.UUID | None = None,
        created_from_reference_project_id: uuid.UUID | None = None,
    ) -> PMBudgetVersion:
        await self._require_project(project_id)
        try:
            return await self.budgets.create_version(
                project_id=project_id,
                name=name,
                kind=kind,
                status="draft",
                created_from_version_id=created_from_version_id,
                created_from_reference_project_id=created_from_reference_project_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    async def list_versions(self, project_id: uuid.UUID) -> list[PMBudgetVersion]:
        await self._require_project(project_id)
        return await self.budgets.list_versions(project_id)

    async def add_line(self, project_id: uuid.UUID, version_id: uuid.UUID, **fields: Any) -> PMBudgetLine:
        version = await self.budgets.get_version(version_id)
        if version is None or version.project_id != project_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget version not found")
        if version.status == "approved":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot modify lines of an approved budget version",
            )
        try:
            return await self.budgets.create_line(version_id=version_id, **fields)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    async def list_lines(self, project_id: uuid.UUID, version_id: uuid.UUID) -> list[PMBudgetLine]:
        version = await self.budgets.get_version(version_id)
        if version is None or version.project_id != project_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget version not found")
        return await self.budgets.list_lines(version_id)

    async def list_lines_with_activity(
        self,
        project_id: uuid.UUID,
        version_id: uuid.UUID,
    ) -> list[tuple[PMBudgetLine, PMActivity]]:
        version = await self.budgets.get_version(version_id)
        if version is None or version.project_id != project_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget version not found")
        return await self.budgets.list_lines_with_activity(version_id)

    async def set_contingency(
        self,
        project_id: uuid.UUID,
        version_id: uuid.UUID,
        percentage: Decimal,
    ) -> PMContingency:
        version = await self.budgets.get_version(version_id)
        if version is None or version.project_id != project_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget version not found")
        if version.status == "approved":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot modify contingency of an approved budget version",
            )
        try:
            return await self.budgets.upsert_contingency(version_id, percentage)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    async def _resolve_rzp_area_kind_id(self, project_id: uuid.UUID) -> uuid.UUID | None:
        proj_settings = await self.settings.get_for_project(project_id)
        if proj_settings is not None and proj_settings.rzp_area_kind_id is not None:
            return proj_settings.rzp_area_kind_id
        default_kind = await self.area_kinds.get_default_rzp()
        return default_kind.id if default_kind is not None else None

    async def approve_version(
        self,
        version_id: uuid.UUID,
        *,
        approved_by: uuid.UUID | None,
        project_id: uuid.UUID | None = None,
    ) -> PMBudgetVersion:
        """Approve a draft budget version, freezing every line's basis quantity and project RZP area.

        Per budget rules 6.3, later edits to ``pm_project_area`` never alter an
        approved version's stored basis quantities or ``rzp_area_at_approval``.
        """
        version = await self.budgets.get_version(version_id)
        if version is None or (project_id is not None and version.project_id != project_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget version not found")
        if version.status == "approved":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Budget version is already approved",
            )

        area_totals = await self.areas.totals_by_kind(version.project_id)
        rzp_kind_id = await self._resolve_rzp_area_kind_id(version.project_id)
        version.rzp_area_at_approval = area_totals.get(rzp_kind_id, Decimal("0")) if rzp_kind_id is not None else None

        lines = await self.budgets.list_lines(version.id)
        for line in lines:
            if line.basis_type == "area_kinds":
                line.basis_quantity_at_approval = sum(
                    (area_totals.get(uuid.UUID(str(k)), Decimal("0")) for k in (line.basis_area_kind_ids or ())),
                    Decimal("0"),
                )
            else:
                line.basis_quantity_at_approval = (
                    line.basis_quantity if line.basis_quantity is not None else Decimal("0")
                )

        version.status = "approved"
        version.approved_by = approved_by
        version.approved_at = _utcnow()
        await self.session.flush()
        return version

    async def recalculate_from_current_areas(
        self,
        source_version_id: uuid.UUID,
        *,
        project_id: uuid.UUID | None = None,
        name: str | None = None,
        kind: str | None = None,
    ) -> PMBudgetVersion:
        """Create a new draft version copied from *source_version_id* that follows live areas."""
        source = await self.budgets.get_version(source_version_id)
        if source is None or (project_id is not None and source.project_id != project_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget version not found")

        new_version = await self.budgets.create_version(
            project_id=source.project_id,
            name=(name.strip() if name else f"{source.name} (recalculated)"),
            kind=kind or source.kind,
            status="draft",
            created_from_version_id=source.id,
        )

        for line in await self.budgets.list_lines(source.id):
            await self.budgets.create_line(
                version_id=new_version.id,
                activity_id=line.activity_id,
                label=line.label,
                sort_order=line.sort_order,
                basis_type=line.basis_type,
                basis_area_kind_ids=list(line.basis_area_kind_ids or ()),
                basis_quantity=line.basis_quantity,
                basis_unit=line.basis_unit,
                rate=line.rate,
                typed_amount=line.typed_amount,
                rate_source_type=line.rate_source_type,
                rate_source_id=line.rate_source_id,
                rate_source_label=line.rate_source_label,
                source_rate=line.source_rate,
                note=line.note,
            )

        contingency = await self.budgets.get_contingency(source.id)
        if contingency is not None:
            await self.budgets.upsert_contingency(new_version.id, contingency.percentage)

        return new_version


# ── T04a: Commercial records & payment confirmation service ─────────────────


class CommercialRecordsService:
    """Manage commercial records and payment net/VAT confirmation (zero finance side effects)."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = CommercialRepository(session)

    async def create_payment(
        self,
        *,
        project_id: uuid.UUID,
        payment_date: date,
        gross: Decimal,
        commitment_id: uuid.UUID | None = None,
        contragent_id: uuid.UUID | None = None,
        vat_treatment: str | None = None,
        typed_vat_rate: Decimal | None = None,
        currency: str = "EUR",
        is_advance: bool = False,
        is_opening: bool = False,
        document_id: uuid.UUID | None = None,
    ) -> PMPayment:
        """Create a draft payment (``net`` and ``vat`` stay None until confirmed)."""
        project = await self.session.get(Project, project_id)
        if project is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
        if commitment_id is not None:
            commitment = await self.repo.get_commitment(commitment_id)
            if commitment is None or commitment.project_id != project_id:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Commitment not found")
        return await self.repo.create_payment(
            project_id=project_id,
            commitment_id=commitment_id,
            contragent_id=contragent_id,
            payment_date=payment_date,
            gross=gross,
            net=None,
            vat=None,
            vat_treatment=vat_treatment,
            typed_vat_rate=typed_vat_rate,
            currency=currency,
            is_advance=is_advance,
            is_opening=is_opening,
            status="draft",
            document_id=document_id,
        )

    async def list_payments(
        self,
        project_id: uuid.UUID,
        *,
        commitment_id: uuid.UUID | None = None,
        status_filter: str | None = None,
    ) -> list[PMPayment]:
        return await self.repo.list_payments(project_id, commitment_id=commitment_id, status=status_filter)

    async def confirm_payment(
        self,
        payment_id: uuid.UUID,
        *,
        project_id: uuid.UUID | None = None,
    ) -> PMPayment:
        """Derive and store ``net`` and ``vat`` per budget rules 6.1 and confirm the payment.

        Refuses confirmation (HTTP 422) if net cannot be derived, leaving the
        payment in ``draft`` status with ``net=None`` and ``vat=None``.
        """
        payment = await self.repo.get_payment(payment_id)
        if payment is None or (project_id is not None and payment.project_id != project_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment not found")
        if payment.status == "void":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot confirm a void payment",
            )

        invoice_shares: list[InvoiceSettlementShare] = []
        if payment.vat_treatment in (None, "from_settlements"):
            settlements = await self.repo.list_settlements(payment_id=payment.id)
            for settlement in settlements:
                if settlement.invoice_id is None:
                    continue
                invoice = await self.repo.get_invoice(settlement.invoice_id)
                if invoice is None or invoice.status == "void":
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        detail="Cannot derive VAT from a missing or void invoice",
                    )
                if invoice.currency.upper() != payment.currency.upper():
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        detail="Settled invoice currency must match payment currency",
                    )
                invoice_shares.append(
                    InvoiceSettlementShare(
                        settled_gross=settlement.amount,
                        invoice_net=invoice.net,
                        invoice_vat=invoice.vat,
                    )
                )

        try:
            net, vat, effective_treatment = derive_payment_net_and_vat(
                gross=payment.gross,
                vat_treatment=payment.vat_treatment,
                typed_vat_rate=payment.typed_vat_rate,
                invoice_settlements=invoice_shares,
            )
        except PaymentDerivationError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc

        payment.net = net
        payment.vat = vat
        payment.vat_treatment = effective_treatment
        payment.status = "confirmed"
        await self.session.flush()
        return payment

    async def record_opening_position(
        self,
        *,
        commitment_id: uuid.UUID,
        as_of_date: date,
        certified: Decimal,
        paid: Decimal,
        retention_held: Decimal = Decimal("0"),
        project_id: uuid.UUID | None = None,
    ) -> tuple[PMAct | None, PMInvoice | None, PMPayment | None]:
        """Record an opening position on a running contract (budget-rules.md 6.2).

        - Mode ``acts``: creates an opening confirmed ``PMAct`` with
          ``cumulative_value=certified`` and ``retention=retention_held``.
        - Mode ``invoices``: creates an opening confirmed ``PMInvoice`` with
          ``net=certified``.
        - Whenever ``paid != 0``, creates and confirms an opening ``PMPayment``
          through :func:`derive_payment_net_and_vat`.
        """
        commitment = await self.repo.get_commitment(commitment_id)
        if commitment is None or (project_id is not None and commitment.project_id != project_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Commitment not found")

        opening_act: PMAct | None = None
        opening_invoice: PMInvoice | None = None
        opening_payment: PMPayment | None = None

        if commitment.certification_mode == "acts":
            if certified != Decimal("0") or retention_held != Decimal("0"):
                opening_act = await self.repo.create_act(
                    commitment_id=commitment.id,
                    act_date=as_of_date,
                    cumulative_value=certified,
                    number="OPENING",
                    retention=retention_held,
                    is_opening=True,
                    status="confirmed",
                )
        elif commitment.certification_mode == "invoices":
            if certified != Decimal("0"):
                opening_invoice = await self.repo.create_invoice(
                    project_id=commitment.project_id,
                    commitment_id=commitment.id,
                    invoice_date=as_of_date,
                    net=certified,
                    vat=Decimal("0"),
                    number="OPENING",
                    currency=commitment.currency,
                    is_credit_note=certified < Decimal("0"),
                    is_opening=True,
                    status="confirmed",
                )
        else:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Unsupported certification_mode: {commitment.certification_mode!r}",
            )

        if paid != Decimal("0"):
            net, vat, treatment = derive_payment_net_and_vat(
                gross=paid,
                vat_treatment="no_vat",
            )
            opening_payment = await self.repo.create_payment(
                project_id=commitment.project_id,
                commitment_id=commitment.id,
                contragent_id=commitment.contragent_id,
                payment_date=as_of_date,
                gross=net + vat,
                net=net,
                vat=vat,
                vat_treatment=treatment,
                currency=commitment.currency,
                is_opening=True,
                status="confirmed",
            )

        return opening_act, opening_invoice, opening_payment


# ── T05: Budget calculation engine service ──────────────────────────────────


class BudgetCalculationService:
    """Load project rows from the database and run the pure ``calc.py`` engine.

    Uses only portable SQLAlchemy queries (works in both SQLite and PostgreSQL
    test lanes) and never writes to any ``finance`` table (R2).
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.activities = ActivityRepository(session)
        self.area_kinds = AreaKindRepository(session)
        self.areas = ProjectAreaRepository(session)
        self.settings = ProjectSettingsRepository(session)
        self.budgets = BudgetRepository(session)
        self.commercial = CommercialRepository(session)

    async def load_project_inputs(
        self,
        project_id: uuid.UUID,
        *,
        version_id: uuid.UUID | None = None,
        planned_months: Sequence[str] | None = None,
        as_of_date: date | None = None,
    ) -> ProjectCalcInput:
        """Load all rows required to calculate *project_id* in O(1) portable queries."""
        project = await self.session.get(Project, project_id)
        if project is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

        proj_settings = await self.settings.get_for_project(project_id)
        currency = (
            proj_settings.currency
            if proj_settings is not None and proj_settings.currency
            else (getattr(project, "currency", None) or "EUR")
        )

        # Load ALL activities (active + inactive) so historical/split codes remain in totals.
        activity_rows = await self.activities.list_all(active_only=False)
        area_kind_rows = await self.area_kinds.list_all(active_only=False)
        area_rows = await self.areas.list_for_project(project_id)

        # Resolve target budget version: explicit version_id if supplied, else latest approved version.
        chosen_version: PMBudgetVersion | None = None
        if version_id is not None:
            chosen_version = await self.budgets.get_version(version_id)
            if chosen_version is None or chosen_version.project_id != project_id:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget version not found")
        else:
            approved_versions = await self.budgets.list_versions(project_id, status="approved")
            if approved_versions:
                chosen_version = approved_versions[-1]

        budget_line_rows: list[PMBudgetLine] = []
        contingency_row: PMContingency | None = None
        if chosen_version is not None:
            budget_line_rows = await self.budgets.list_lines(chosen_version.id)
            contingency_row = await self.budgets.get_contingency(chosen_version.id)

        commitment_rows = await self.commercial.list_commitments(project_id)
        variation_rows = await self.commercial.list_variations_for_project(project_id)
        act_rows = await self.commercial.list_acts_for_project(project_id)
        invoice_rows = await self.commercial.list_invoices(project_id)
        payment_rows = await self.commercial.list_payments(project_id)
        settlement_rows = await self.commercial.list_settlements_for_project(project_id)
        allocation_rows = await self.commercial.list_allocations_for_project(project_id)
        estimate_rows = await self.commercial.list_estimates(project_id)

        return ProjectCalcInput(
            project_id=project_id,
            project_currency=currency,
            rzp_area_kind_id=proj_settings.rzp_area_kind_id if proj_settings is not None else None,
            start_date=proj_settings.start_date if proj_settings is not None else None,
            end_date=proj_settings.end_date if proj_settings is not None else None,
            is_complete=bool(proj_settings.is_complete) if proj_settings is not None else False,
            activities=tuple(
                ActivityInput(
                    id=a.id,
                    code=a.code,
                    name=a.name,
                    parent_id=a.parent_id,
                    sort_order=a.sort_order,
                    is_active=a.is_active,
                    replaced_by=tuple(a.replaced_by or ()),
                )
                for a in activity_rows
            ),
            area_kinds=tuple(
                AreaKindInput(
                    id=k.id,
                    code=k.code,
                    name=k.name,
                    name_en=k.name_en,
                    is_default_rzp=k.is_default_rzp,
                    is_active=k.is_active,
                )
                for k in area_kind_rows
            ),
            project_areas=tuple(
                ProjectAreaInput(
                    id=ar.id,
                    area_kind_id=ar.area_kind_id,
                    area_m2=ar.area_m2,
                    label=ar.label,
                )
                for ar in area_rows
            ),
            budget_version=(
                BudgetVersionInput(
                    id=chosen_version.id,
                    project_id=chosen_version.project_id,
                    name=chosen_version.name,
                    kind=chosen_version.kind,
                    status=chosen_version.status,
                    rzp_area_at_approval=chosen_version.rzp_area_at_approval,
                )
                if chosen_version is not None
                else None
            ),
            budget_lines=tuple(
                BudgetLineInput(
                    id=ln.id,
                    version_id=ln.version_id,
                    activity_id=ln.activity_id,
                    label=ln.label,
                    sort_order=ln.sort_order,
                    basis_type=ln.basis_type,
                    basis_area_kind_ids=tuple(uuid.UUID(str(raw)) for raw in (ln.basis_area_kind_ids or ())),
                    basis_quantity=ln.basis_quantity,
                    basis_unit=ln.basis_unit,
                    basis_quantity_at_approval=ln.basis_quantity_at_approval,
                    rate=ln.rate,
                    typed_amount=ln.typed_amount,
                    rate_source_type=ln.rate_source_type,
                    rate_source_id=ln.rate_source_id,
                    rate_source_label=ln.rate_source_label,
                    source_rate=ln.source_rate,
                    note=ln.note,
                )
                for ln in budget_line_rows
            ),
            contingency=(
                ContingencyInput(
                    version_id=contingency_row.version_id,
                    percentage=contingency_row.percentage,
                )
                if contingency_row is not None
                else None
            ),
            commitments=tuple(
                CommitmentInput(
                    id=c.id,
                    kind=c.kind,
                    certification_mode=c.certification_mode,
                    number=c.number,
                    commitment_date=c.commitment_date,
                    contragent_id=c.contragent_id,
                    value=c.value,
                    currency=c.currency,
                    supersedes_id=c.supersedes_id,
                    status=c.status,
                    payment_term_days=c.payment_term_days,
                    description=c.description,
                )
                for c in commitment_rows
            ),
            variations=tuple(
                VariationInput(
                    id=v.id,
                    commitment_id=v.commitment_id,
                    amount=v.amount,
                    number=v.number,
                    status=v.status,
                    include_in_forecast=v.include_in_forecast,
                )
                for v in variation_rows
            ),
            acts=tuple(
                ActInput(
                    id=a.id,
                    commitment_id=a.commitment_id,
                    act_date=a.act_date,
                    cumulative_value=a.cumulative_value,
                    number=a.number,
                    retention=a.retention,
                    advance_recovery=a.advance_recovery,
                    is_opening=a.is_opening,
                    status=a.status,
                    created_at=a.created_at,
                )
                for a in act_rows
            ),
            invoices=tuple(
                InvoiceInput(
                    id=i.id,
                    invoice_date=i.invoice_date,
                    net=i.net,
                    vat=i.vat,
                    commitment_id=i.commitment_id,
                    act_id=i.act_id,
                    number=i.number,
                    currency=i.currency,
                    is_credit_note=i.is_credit_note,
                    is_opening=i.is_opening,
                    status=i.status,
                )
                for i in invoice_rows
            ),
            payments=tuple(
                PaymentInput(
                    id=p.id,
                    payment_date=p.payment_date,
                    gross=p.gross,
                    net=p.net,
                    vat=p.vat,
                    commitment_id=p.commitment_id,
                    contragent_id=p.contragent_id,
                    vat_treatment=p.vat_treatment,
                    typed_vat_rate=p.typed_vat_rate,
                    currency=p.currency,
                    is_advance=p.is_advance,
                    is_opening=p.is_opening,
                    status=p.status,
                )
                for p in payment_rows
            ),
            settlements=tuple(
                SettlementInput(
                    id=s.id,
                    payment_id=s.payment_id,
                    amount=s.amount,
                    act_id=s.act_id,
                    invoice_id=s.invoice_id,
                )
                for s in settlement_rows
            ),
            allocations=tuple(
                AllocationInput(
                    id=al.id,
                    activity_id=al.activity_id,
                    commitment_id=al.commitment_id,
                    act_id=al.act_id,
                    invoice_id=al.invoice_id,
                    payment_id=al.payment_id,
                    budget_line_id=al.budget_line_id,
                    amount=al.amount,
                    percentage=al.percentage,
                )
                for al in allocation_rows
            ),
            estimates=tuple(
                EstimateInput(
                    id=e.id,
                    activity_id=e.activity_id,
                    amount=e.amount,
                    currency=e.currency,
                    note=e.note,
                    status="confirmed",
                )
                for e in estimate_rows
            ),
            planned_months=tuple(planned_months) if planned_months is not None else None,
            as_of_date=as_of_date,
        )

    async def calculate_project(
        self,
        project_id: uuid.UUID,
        *,
        version_id: uuid.UUID | None = None,
        planned_months: Sequence[str] | None = None,
        as_of_date: date | None = None,
    ) -> ProjectCalculationResult:
        """Load project rows and return the full calculated budget, balances, rates, and cash flow."""
        inputs = await self.load_project_inputs(
            project_id,
            version_id=version_id,
            planned_months=planned_months,
            as_of_date=as_of_date,
        )
        return run_project_calculation(inputs)

    async def calculate_portfolio(
        self,
        user: Any,
        *,
        project_ids: Sequence[uuid.UUID] | None = None,
        currency: str = "EUR",
        planned_months: Sequence[str] | None = None,
        as_of_date: date | None = None,
    ) -> PortfolioCalculationResult:
        """Compute portfolio totals and cash flow across projects where *user* may see financials (R7, 6.3)."""
        allowed = await financials_project_ids(self.session, user)
        if allowed is None:
            # Admin: all live (non-archived) projects, optionally narrowed to project_ids.
            stmt = select(Project.id).where(Project.status != "archived").order_by(Project.created_at, Project.id)
            if project_ids is not None:
                stmt = stmt.where(Project.id.in_(list(project_ids)))
            target_ids = [
                r if isinstance(r, uuid.UUID) else uuid.UUID(str(r))
                for r in (await self.session.execute(stmt)).scalars().all()
            ]
        else:
            if project_ids is not None:
                target_ids = [pid for pid in project_ids if pid in allowed]
            else:
                target_ids = sorted(allowed, key=str)

        project_results: list[ProjectCalculationResult] = []
        for pid in target_ids:
            project_results.append(
                await self.calculate_project(
                    pid,
                    planned_months=planned_months,
                    as_of_date=as_of_date,
                )
            )
        return aggregate_portfolio(project_results, currency=currency)


# ── T04a: Reference projects service ────────────────────────────────────────


class ReferenceProjectService:
    """Manage reference projects, reference areas, and reference rates."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = ReferenceProjectRepository(session)

    async def create_project(self, **fields: Any) -> PMReferenceProject:
        return await self.repo.create_project(**fields)

    async def list_projects(self, *, building_type_tag: str | None = None) -> list[PMReferenceProject]:
        return await self.repo.list_projects(building_type_tag=building_type_tag)

    async def upsert_area(
        self,
        *,
        reference_project_id: uuid.UUID,
        area_kind_id: uuid.UUID,
        area_m2: Decimal,
    ) -> PMReferenceArea:
        if await self.repo.get_project(reference_project_id) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reference project not found")
        try:
            return await self.repo.upsert_area(
                reference_project_id=reference_project_id,
                area_kind_id=area_kind_id,
                area_m2=area_m2,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    async def create_rate(self, *, reference_project_id: uuid.UUID, **fields: Any) -> PMReferenceRate:
        if await self.repo.get_project(reference_project_id) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reference project not found")
        try:
            return await self.repo.create_rate(reference_project_id=reference_project_id, **fields)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc


__all__ = [
    "BudgetCalculationService",
    "BudgetVersionService",
    "CommercialRecordsService",
    "CostCatalogueService",
    "InvoiceSettlementShare",
    "MemberFinancialsService",
    "PaymentDerivationError",
    "ReferenceProjectService",
    "can_see_financials",
    "derive_payment_net_and_vat",
    "financials_project_ids",
    "parse_activity_paste_text",
    "require_financials",
    "resolve_line_basis_quantity",
    "resolve_version_rzp_area",
    "user_has_any_financials",
    "validate_and_normalise_eik",
]
