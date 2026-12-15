"""PM Cost ORM models.

Tables:
    pm_member_financials - per-project financials permission grant for a user (T03a).
    pm_activity          - firm-wide activity catalogue with permanent IDs.
    pm_area_kind         - firm list of area kinds (RZP with basement, garage, ...).
    pm_project_area      - project area entries in m2.
    pm_project_settings  - project currency, RZP area kind, building tag, dates, completion.
    pm_reference_project - past reference projects for rate reuse and comparison.
    pm_reference_area    - reference project area entries in m2.
    pm_reference_rate    - reference project rates or amounts per activity and basis.
    pm_budget_version    - project budget versions (draft / approved with frozen RZP).
    pm_budget_line       - budget lines per version and activity (multiple per activity).
    pm_contingency       - contingency percentage on a budget version.
    pm_commitment        - contract, award, or direct cost commitment.
    pm_variation         - variation orders on a commitment.
    pm_act               - Act 19 cumulative progress protocols on a commitment.
    pm_invoice           - commercial invoices and credit notes.
    pm_payment           - gross bank payments with derived net and VAT at confirmation.
    pm_settlement        - gross payment settlements against acts or invoices.
    pm_allocation        - activity / budget-line allocations for commitments, acts, invoices or payments.
    pm_estimate          - typed cost estimates for uncontracted work per activity.
    pm_code_note         - timestamped notes per project and activity.
    pm_contragent_eik    - unique normalised Bulgarian EIK index pointing to oe_contacts_contact.

Document columns reference ``oe_documents_document.id`` by ID only. No table in
``pm_cost`` triggers or writes to ``finance``.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_types import MoneyType, SafeDate
from app.database import GUID, Base, _utcnow

# ── Canonical domain enums / allowed values ─────────────────────────────────

BUDGET_VERSION_KINDS: tuple[str, ...] = ("preliminary", "original", "working_design", "current")
BUDGET_VERSION_STATUSES: tuple[str, ...] = ("draft", "approved")
BUDGET_LINE_BASIS_TYPES: tuple[str, ...] = ("area_kinds", "quantity")
RATE_SOURCE_TYPES: tuple[str, ...] = ("project_version", "reference_project", "manual")

COMMITMENT_KINDS: tuple[str, ...] = ("contract", "award", "direct")
CERTIFICATION_MODES: tuple[str, ...] = ("acts", "invoices")
PM_ROLES: tuple[str, ...] = ("party", "observer")
RECORD_STATUSES: tuple[str, ...] = ("draft", "confirmed", "void")
VARIATION_STATUSES: tuple[str, ...] = ("approved", "pending", "rejected")
VAT_TREATMENTS: tuple[str, ...] = ("from_settlements", "no_vat", "reverse_charge", "typed_rate")

#: Canonical firm-level area kinds seeded by :meth:`AreaKindRepository.ensure_defaults`.
DEFAULT_AREA_KINDS: tuple[dict[str, object], ...] = (
    {
        "code": "rzp_with_basement",
        "name": "РЗП със сутерен",
        "name_en": "GFA with basement",
        "sort_order": 10,
        "is_default_rzp": True,
    },
    {
        "code": "garage",
        "name": "Гараж",
        "name_en": "Garage",
        "sort_order": 20,
        "is_default_rzp": False,
    },
    {
        "code": "ground_floor",
        "name": "Партер",
        "name_en": "Ground floor",
        "sort_order": 30,
        "is_default_rzp": False,
    },
    {
        "code": "offices",
        "name": "Офиси",
        "name_en": "Offices",
        "sort_order": 40,
        "is_default_rzp": False,
    },
    {
        "code": "roof",
        "name": "Покрив",
        "name_en": "Roof",
        "sort_order": 50,
        "is_default_rzp": False,
    },
    {
        "code": "landscaping",
        "name": "Озеленяване",
        "name_en": "Landscaping",
        "sort_order": 60,
        "is_default_rzp": False,
    },
    {
        "code": "rentable",
        "name": "Отдаваема площ",
        "name_en": "Rentable area",
        "sort_order": 70,
        "is_default_rzp": False,
    },
    {
        "code": "other",
        "name": "Друго",
        "name_en": "Other",
        "sort_order": 80,
        "is_default_rzp": False,
    },
)


# ── T03a: Financials permission grants ──────────────────────────────────────


class PMMemberFinancials(Base):
    """Per-project financials permission grant for a project member.

    Kept in its own table so the core ``oe_teams_membership`` table stays
    untouched. Absence of a row means a non-admin member may not see financial
    data (budgets, amounts, rates, prices, financial documents or BOQs) on that
    project.
    """

    __tablename__ = "pm_member_financials"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "user_id",
            name="uq_pm_member_financials_project_user",
        ),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("oe_projects_project.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("oe_users_user.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    granted_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("oe_users_user.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
    )
    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utcnow,
        server_default=func.now(),
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<PMMemberFinancials project={self.project_id} user={self.user_id}>"


# ── Firm-wide catalogues ────────────────────────────────────────────────────


class PMActivity(Base):
    """Node in the firm-wide activity catalogue.

    Every activity carries a permanent UUID primary key (``id``). Renaming or
    re-coding updates the row in place so ``id`` never changes. Splitting an
    activity marks it inactive (``is_active = False``), creates the new
    activities, and records their IDs as strings in ``replaced_by``.
    """

    __tablename__ = "pm_activity"
    __table_args__ = (
        Index(
            "uq_pm_activity_active_code",
            "code",
            unique=True,
            postgresql_where=text("is_active IS TRUE"),
        ),
    )

    code: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("pm_activity.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        index=True,
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    # List of replacement activity UUID strings recorded when an activity is split or replaced.
    replaced_by: Mapped[list[str] | None] = mapped_column(JSON, nullable=True, default=None)

    def __repr__(self) -> str:
        return f"<PMActivity {self.code} ({self.name})>"


class PMAreaKind(Base):
    """Firm-wide catalogue of measurement area kinds (GFA with basement, garage, etc.)."""

    __tablename__ = "pm_area_kind"
    __table_args__ = (UniqueConstraint("code", name="uq_pm_area_kind_code"),)

    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    name_en: Mapped[str | None] = mapped_column(String(200), nullable=True, default=None)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    is_default_rzp: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))

    def __repr__(self) -> str:
        return f"<PMAreaKind {self.code} ({self.name})>"


# ── Project areas & settings ────────────────────────────────────────────────


class PMProjectArea(Base):
    """A measured area entry (in m2) belonging to a project."""

    __tablename__ = "pm_project_area"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "area_kind_id",
            "label",
            name="uq_pm_project_area_project_kind_label",
        ),
        CheckConstraint("area_m2 >= 0", name="area_m2_non_negative"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("oe_projects_project.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    area_kind_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("pm_area_kind.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    label: Mapped[str] = mapped_column(String(200), nullable=False, default="", server_default="")
    area_m2: Mapped[Decimal] = mapped_column(MoneyType(18, 4), nullable=False)

    def __repr__(self) -> str:
        return f"<PMProjectArea project={self.project_id} kind={self.area_kind_id} m2={self.area_m2}>"


class PMProjectSettings(Base):
    """PM Control cost settings for a project (1:1 with ``oe_projects_project``)."""

    __tablename__ = "pm_project_settings"
    __table_args__ = (UniqueConstraint("project_id", name="uq_pm_project_settings_project"),)

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("oe_projects_project.id", ondelete="CASCADE"),
        nullable=False,
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="EUR", server_default="EUR")
    rzp_area_kind_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("pm_area_kind.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        index=True,
    )
    building_type_tag: Mapped[str | None] = mapped_column(String(100), nullable=True, default=None)
    start_date: Mapped[date | None] = mapped_column(SafeDate(), nullable=True, default=None)
    end_date: Mapped[date | None] = mapped_column(SafeDate(), nullable=True, default=None)
    is_complete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))

    def __repr__(self) -> str:
        return f"<PMProjectSettings project={self.project_id} currency={self.currency}>"


# ── Reference projects & rates ──────────────────────────────────────────────


class PMReferenceProject(Base):
    """A past project kept only as areas and rates per activity for benchmarking and reuse."""

    __tablename__ = "pm_reference_project"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    building_type_tag: Mapped[str | None] = mapped_column(String(100), nullable=True, default=None, index=True)
    rzp_area_kind_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("pm_area_kind.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="EUR", server_default="EUR")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")

    def __repr__(self) -> str:
        return f"<PMReferenceProject {self.name} ({self.year})>"


class PMReferenceArea(Base):
    """Measured area entry (m2) of a reference project."""

    __tablename__ = "pm_reference_area"
    __table_args__ = (
        UniqueConstraint(
            "reference_project_id",
            "area_kind_id",
            name="uq_pm_reference_area_project_kind",
        ),
        CheckConstraint("area_m2 >= 0", name="area_m2_non_negative"),
    )

    reference_project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("pm_reference_project.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    area_kind_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("pm_area_kind.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    area_m2: Mapped[Decimal] = mapped_column(MoneyType(18, 4), nullable=False)

    def __repr__(self) -> str:
        return f"<PMReferenceArea ref={self.reference_project_id} kind={self.area_kind_id} m2={self.area_m2}>"


class PMReferenceRate(Base):
    """Reference unit rate or lump-sum amount for an activity on a reference project."""

    __tablename__ = "pm_reference_rate"
    __table_args__ = (CheckConstraint("rate IS NOT NULL OR amount IS NOT NULL", name="rate_or_amount"),)

    reference_project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("pm_reference_project.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    activity_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("pm_activity.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    label: Mapped[str] = mapped_column(String(255), nullable=False, default="", server_default="")
    basis_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default="area_kinds", server_default="area_kinds"
    )
    basis_area_kind_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    basis_unit: Mapped[str | None] = mapped_column(String(40), nullable=True, default=None)
    rate: Mapped[Decimal | None] = mapped_column(MoneyType(18, 4), nullable=True, default=None)
    amount: Mapped[Decimal | None] = mapped_column(MoneyType(18, 4), nullable=True, default=None)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="EUR", server_default="EUR")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")

    def __repr__(self) -> str:
        return f"<PMReferenceRate ref={self.reference_project_id} activity={self.activity_id}>"


# ── Budgets ─────────────────────────────────────────────────────────────────


class PMBudgetVersion(Base):
    """A versioned project budget (preliminary, original, working design, current).

    Draft versions follow live project areas. Approving a version snapshots the
    project's RZP area in ``rzp_area_at_approval`` and each line's basis quantity
    in ``PMBudgetLine.basis_quantity_at_approval``.
    """

    __tablename__ = "pm_budget_version"
    __table_args__ = (
        CheckConstraint(
            "NOT (created_from_version_id IS NOT NULL AND created_from_reference_project_id IS NOT NULL)",
            name="single_source",
        ),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("oe_projects_project.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="preliminary", server_default="preliminary")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", server_default="draft", index=True)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("oe_users_user.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    rzp_area_at_approval: Mapped[Decimal | None] = mapped_column(MoneyType(18, 4), nullable=True, default=None)
    created_from_version_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("pm_budget_version.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
    )
    created_from_reference_project_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("pm_reference_project.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
    )

    def __repr__(self) -> str:
        return f"<PMBudgetVersion {self.name} ({self.kind}/{self.status})>"


class PMBudgetLine(Base):
    """A budget line belonging to a budget version and activity.

    Multiple lines per activity are allowed (for example separate offices and
    garage bases under the same activity code).
    """

    __tablename__ = "pm_budget_line"

    version_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("pm_budget_version.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    activity_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("pm_activity.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    label: Mapped[str] = mapped_column(String(255), nullable=False, default="", server_default="")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    basis_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default="area_kinds", server_default="area_kinds"
    )
    # List of pm_area_kind UUID strings summed when basis_type == "area_kinds".
    basis_area_kind_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    basis_quantity: Mapped[Decimal | None] = mapped_column(MoneyType(18, 4), nullable=True, default=None)
    basis_unit: Mapped[str | None] = mapped_column(String(40), nullable=True, default=None)
    basis_quantity_at_approval: Mapped[Decimal | None] = mapped_column(MoneyType(18, 4), nullable=True, default=None)
    rate: Mapped[Decimal | None] = mapped_column(MoneyType(18, 4), nullable=True, default=None)
    typed_amount: Mapped[Decimal | None] = mapped_column(MoneyType(18, 4), nullable=True, default=None)
    rate_source_type: Mapped[str | None] = mapped_column(String(32), nullable=True, default=None)
    rate_source_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, default=None)
    rate_source_label: Mapped[str | None] = mapped_column(String(255), nullable=True, default=None)
    source_rate: Mapped[Decimal | None] = mapped_column(MoneyType(18, 4), nullable=True, default=None)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")

    def __repr__(self) -> str:
        return f"<PMBudgetLine version={self.version_id} activity={self.activity_id} label={self.label!r}>"


class PMContingency(Base):
    """Contingency percentage attached to a budget version."""

    __tablename__ = "pm_contingency"
    __table_args__ = (
        UniqueConstraint("version_id", name="uq_pm_contingency_version"),
        CheckConstraint("percentage >= 0", name="percentage_non_negative"),
    )

    version_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("pm_budget_version.id", ondelete="CASCADE"),
        nullable=False,
    )
    percentage: Mapped[Decimal] = mapped_column(
        MoneyType(9, 4),
        nullable=False,
        default=Decimal("0"),
        server_default="0",
    )

    def __repr__(self) -> str:
        return f"<PMContingency version={self.version_id} pct={self.percentage}>"


# ── Commercial records ──────────────────────────────────────────────────────


class PMCommitment(Base):
    """A supervised contract, pre-contract award, or direct-cost commitment.

    Separate from ``oe_contracts_contract`` so investor-contractor agreements
    where PM acts as observer can be tracked with zero events, notifications,
    retention ledgers, or finance postings (R2).
    """

    __tablename__ = "pm_commitment"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("oe_projects_project.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="contract",
        server_default="contract",
        index=True,
    )
    certification_mode: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="acts",
        server_default="acts",
    )
    number: Mapped[str] = mapped_column(String(100), nullable=False, default="", server_default="")
    commitment_date: Mapped[date | None] = mapped_column(SafeDate(), nullable=True, default=None)
    contragent_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("oe_contacts_contact.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        index=True,
    )
    pm_role: Mapped[str] = mapped_column(String(20), nullable=False, default="observer", server_default="observer")
    value: Mapped[Decimal] = mapped_column(MoneyType(18, 4), nullable=False, default=Decimal("0"), server_default="0")
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="EUR", server_default="EUR")
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("pm_commitment.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", server_default="draft", index=True)
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("oe_documents_document.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        index=True,
    )
    payment_term_days: Mapped[int] = mapped_column(Integer, nullable=False, default=30, server_default="30")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")

    def __repr__(self) -> str:
        return f"<PMCommitment {self.kind} {self.number!r} ({self.status})>"


class PMVariation(Base):
    """A variation order against a commitment."""

    __tablename__ = "pm_variation"

    commitment_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("pm_commitment.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    number: Mapped[str] = mapped_column(String(100), nullable=False, default="", server_default="")
    amount: Mapped[Decimal] = mapped_column(MoneyType(18, 4), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending",
        server_default="pending",
        index=True,
    )
    include_in_forecast: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    description: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("oe_documents_document.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        index=True,
    )

    def __repr__(self) -> str:
        return f"<PMVariation commitment={self.commitment_id} {self.number!r} {self.amount} ({self.status})>"


class PMAct(Base):
    """An Act 19 cumulative certification protocol against a commitment."""

    __tablename__ = "pm_act"

    commitment_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("pm_commitment.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    number: Mapped[str] = mapped_column(String(100), nullable=False, default="", server_default="")
    act_date: Mapped[date] = mapped_column(SafeDate(), nullable=False, index=True)
    period_start: Mapped[date | None] = mapped_column(SafeDate(), nullable=True, default=None)
    period_end: Mapped[date | None] = mapped_column(SafeDate(), nullable=True, default=None)
    period_label: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    cumulative_value: Mapped[Decimal] = mapped_column(MoneyType(18, 4), nullable=False)
    retention: Mapped[Decimal] = mapped_column(
        MoneyType(18, 4),
        nullable=False,
        default=Decimal("0"),
        server_default="0",
    )
    advance_recovery: Mapped[Decimal] = mapped_column(
        MoneyType(18, 4),
        nullable=False,
        default=Decimal("0"),
        server_default="0",
    )
    is_opening: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", server_default="draft", index=True)
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("oe_documents_document.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        index=True,
    )

    def __repr__(self) -> str:
        return f"<PMAct commitment={self.commitment_id} {self.number!r} cum={self.cumulative_value}>"


class PMInvoice(Base):
    """A commercial invoice or credit note tracked for cost control (no GL posting)."""

    __tablename__ = "pm_invoice"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("oe_projects_project.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    commitment_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("pm_commitment.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        index=True,
    )
    act_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("pm_act.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        index=True,
    )
    number: Mapped[str] = mapped_column(String(100), nullable=False, default="", server_default="")
    invoice_date: Mapped[date] = mapped_column(SafeDate(), nullable=False, index=True)
    issuer_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("oe_contacts_contact.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        index=True,
    )
    recipient_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("oe_contacts_contact.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        index=True,
    )
    net: Mapped[Decimal] = mapped_column(MoneyType(18, 4), nullable=False)
    vat: Mapped[Decimal] = mapped_column(MoneyType(18, 4), nullable=False, default=Decimal("0"), server_default="0")
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="EUR", server_default="EUR")
    is_credit_note: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    is_opening: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", server_default="draft", index=True)
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("oe_documents_document.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        index=True,
    )

    def __repr__(self) -> str:
        return f"<PMInvoice {self.number!r} net={self.net} vat={self.vat} ({self.status})>"


class PMPayment(Base):
    """A gross bank payment.

    ``gross`` is authoritative. ``net`` and ``vat`` are derived per budget rules
    6.1 and stored when the payment is confirmed. A payment whose net cannot be
    derived stays ``draft`` and cannot be confirmed.
    """

    __tablename__ = "pm_payment"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("oe_projects_project.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    commitment_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("pm_commitment.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        index=True,
    )
    contragent_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("oe_contacts_contact.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        index=True,
    )
    payment_date: Mapped[date] = mapped_column(SafeDate(), nullable=False, index=True)
    gross: Mapped[Decimal] = mapped_column(MoneyType(18, 2), nullable=False)
    net: Mapped[Decimal | None] = mapped_column(MoneyType(18, 2), nullable=True, default=None)
    vat: Mapped[Decimal | None] = mapped_column(MoneyType(18, 2), nullable=True, default=None)
    vat_treatment: Mapped[str | None] = mapped_column(String(32), nullable=True, default=None)
    typed_vat_rate: Mapped[Decimal | None] = mapped_column(MoneyType(9, 4), nullable=True, default=None)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="EUR", server_default="EUR")
    is_advance: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    is_opening: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", server_default="draft", index=True)
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("oe_documents_document.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        index=True,
    )

    def __repr__(self) -> str:
        return f"<PMPayment date={self.payment_date} gross={self.gross} ({self.status})>"


class PMSettlement(Base):
    """Links a gross payment share to an act or an invoice."""

    __tablename__ = "pm_settlement"
    __table_args__ = (
        CheckConstraint(
            "(act_id IS NOT NULL AND invoice_id IS NULL) OR (act_id IS NULL AND invoice_id IS NOT NULL)",
            name="act_or_invoice",
        ),
    )

    payment_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("pm_payment.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    act_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("pm_act.id", ondelete="CASCADE"),
        nullable=True,
        default=None,
        index=True,
    )
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("pm_invoice.id", ondelete="CASCADE"),
        nullable=True,
        default=None,
        index=True,
    )
    amount: Mapped[Decimal] = mapped_column(MoneyType(18, 2), nullable=False)

    def __repr__(self) -> str:
        return f"<PMSettlement payment={self.payment_id} amount={self.amount}>"


class PMAllocation(Base):
    """Allocates a commitment, act, invoice or payment to an activity and optional budget line."""

    __tablename__ = "pm_allocation"
    __table_args__ = (
        CheckConstraint(
            "(CASE WHEN commitment_id IS NOT NULL THEN 1 ELSE 0 END "
            "+ CASE WHEN act_id IS NOT NULL THEN 1 ELSE 0 END "
            "+ CASE WHEN invoice_id IS NOT NULL THEN 1 ELSE 0 END "
            "+ CASE WHEN payment_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
            name="single_target",
        ),
        CheckConstraint(
            "(amount IS NOT NULL AND percentage IS NULL) OR (amount IS NULL AND percentage IS NOT NULL)",
            name="amount_or_percentage",
        ),
    )

    commitment_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("pm_commitment.id", ondelete="CASCADE"),
        nullable=True,
        default=None,
        index=True,
    )
    act_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("pm_act.id", ondelete="CASCADE"),
        nullable=True,
        default=None,
        index=True,
    )
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("pm_invoice.id", ondelete="CASCADE"),
        nullable=True,
        default=None,
        index=True,
    )
    payment_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("pm_payment.id", ondelete="CASCADE"),
        nullable=True,
        default=None,
        index=True,
    )
    activity_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("pm_activity.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    budget_line_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("pm_budget_line.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        index=True,
    )
    amount: Mapped[Decimal | None] = mapped_column(MoneyType(18, 4), nullable=True, default=None)
    percentage: Mapped[Decimal | None] = mapped_column(MoneyType(9, 4), nullable=True, default=None)

    def __repr__(self) -> str:
        return f"<PMAllocation activity={self.activity_id} amount={self.amount} pct={self.percentage}>"


# ── Estimates & notes ───────────────────────────────────────────────────────


class PMEstimate(Base):
    """Typed estimate for uncontracted work on a project activity."""

    __tablename__ = "pm_estimate"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("oe_projects_project.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    activity_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("pm_activity.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    amount: Mapped[Decimal] = mapped_column(MoneyType(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="EUR", server_default="EUR")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")

    def __repr__(self) -> str:
        return f"<PMEstimate project={self.project_id} activity={self.activity_id} amount={self.amount}>"


class PMCodeNote(Base):
    """Timestamped note attached to a project and activity."""

    __tablename__ = "pm_code_note"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("oe_projects_project.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    activity_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("pm_activity.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    text: Mapped[str] = mapped_column(Text, nullable=False)
    author_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("oe_users_user.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        index=True,
    )
    noted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utcnow,
        server_default=func.now(),
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<PMCodeNote project={self.project_id} activity={self.activity_id}>"


# ── Contragent EIK index ────────────────────────────────────────────────────


class PMContragentEIK(Base):
    """Unique index mapping a normalised Bulgarian EIK (9 or 13 digits) to a Contact.

    EIK values are validated with ``app.core.party_identifiers.bg.check_eik``
    and normalised by stripping separators and any leading ``BG`` prefix.
    """

    __tablename__ = "pm_contragent_eik"
    __table_args__ = (UniqueConstraint("eik", name="uq_pm_contragent_eik_eik"),)

    eik: Mapped[str] = mapped_column(String(13), nullable=False)
    contact_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("oe_contacts_contact.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    def __repr__(self) -> str:
        return f"<PMContragentEIK eik={self.eik} contact={self.contact_id}>"
