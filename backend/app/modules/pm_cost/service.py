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
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Role, _resolve_role
from app.database import _utcnow
from app.modules.contacts.models import Contact
from app.modules.pm_cost.models import (
    PMActivity,
    PMAreaKind,
    PMBudgetLine,
    PMBudgetVersion,
    PMContingency,
    PMContragentEIK,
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

_CENT = Decimal("0.01")
_HUNDRED = Decimal("100")


class PaymentDerivationError(ValueError):
    """Raised when a payment's net and VAT cannot be derived per budget rules 6.1."""


@dataclass(frozen=True)
class InvoiceSettlementShare:
    """Gross payment share applied to one invoice, with that invoice's net and VAT."""

    settled_gross: Decimal
    invoice_net: Decimal
    invoice_vat: Decimal


def derive_payment_net_and_vat(
    *,
    gross: Decimal,
    vat_treatment: str | None,
    typed_vat_rate: Decimal | None = None,
    invoice_settlements: Sequence[InvoiceSettlementShare] = (),
) -> tuple[Decimal, Decimal, str]:
    """Derive ``(net, vat, effective_vat_treatment)`` for a gross bank payment.

    Follows ``docs/pm-control/budget-rules.md`` section 6.1:
    - Never assumes a VAT rate.
    - ``net`` is rounded half-up to 2 decimal places when stored.
    - ``vat = gross - net`` so ``net + vat == gross`` always holds.
    - Raises :class:`PaymentDerivationError` whenever net cannot be derived.
    """
    gross_q = Decimal(str(gross)).quantize(_CENT, rounding=ROUND_HALF_UP)

    if vat_treatment in ("no_vat", "reverse_charge"):
        return gross_q, Decimal("0.00"), vat_treatment

    if vat_treatment == "typed_rate":
        if typed_vat_rate is None:
            raise PaymentDerivationError("typed_vat_rate is required when vat_treatment is 'typed_rate'")
        rate_dec = Decimal(str(typed_vat_rate))
        if rate_dec < 0:
            raise PaymentDerivationError("typed_vat_rate must be non-negative")
        divisor = Decimal("1") + (rate_dec / _HUNDRED)
        net = (gross_q / divisor).quantize(_CENT, rounding=ROUND_HALF_UP)
        vat = gross_q - net
        return net, vat, "typed_rate"

    if vat_treatment in (None, "from_settlements"):
        if not invoice_settlements:
            raise PaymentDerivationError(
                "Payment cannot be confirmed without invoice settlements or an explicit VAT treatment"
            )
        total_settled = sum(
            (Decimal(str(share.settled_gross)) for share in invoice_settlements),
            Decimal("0"),
        ).quantize(_CENT, rounding=ROUND_HALF_UP)
        if total_settled != gross_q:
            raise PaymentDerivationError(
                f"Invoice settlement total ({total_settled}) must equal payment gross ({gross_q})"
            )

        net_unrounded = Decimal("0")
        for share in invoice_settlements:
            settled = Decimal(str(share.settled_gross))
            inv_net = Decimal(str(share.invoice_net))
            inv_vat = Decimal(str(share.invoice_vat))
            inv_gross = inv_net + inv_vat
            if inv_gross == 0:
                raise PaymentDerivationError("Cannot derive payment net from a zero-gross invoice")
            net_unrounded += settled * inv_net / inv_gross

        net = net_unrounded.quantize(_CENT, rounding=ROUND_HALF_UP)
        vat = gross_q - net
        return net, vat, "from_settlements"

    raise PaymentDerivationError(f"Unsupported VAT treatment: {vat_treatment!r}")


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


# ── T04a: Catalogues & EIK index service ────────────────────────────────────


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
        return await self.area_kinds.list_all(active_only=active_only)

    async def update_area_kind(self, area_kind_id: uuid.UUID, **fields: Any) -> PMAreaKind:
        try:
            return await self.area_kinds.update(area_kind_id, **fields)
        except LookupError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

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
    "require_financials",
    "resolve_line_basis_quantity",
    "resolve_version_rzp_area",
    "user_has_any_financials",
    "validate_and_normalise_eik",
]
