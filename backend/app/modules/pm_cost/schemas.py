"""Pydantic schemas for PM Cost financials permissions and cost data model."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

BudgetVersionKind = Literal["preliminary", "original", "working_design", "current"]
BudgetVersionStatus = Literal["draft", "approved"]
BudgetLineBasisType = Literal["area_kinds", "quantity"]
RateSourceType = Literal["project_version", "reference_project", "manual"]
CommitmentKind = Literal["contract", "award", "direct"]
CertificationMode = Literal["acts", "invoices"]
PMRole = Literal["party", "observer"]
RecordStatus = Literal["draft", "confirmed", "void"]
VariationStatus = Literal["approved", "pending", "rejected"]
VatTreatment = Literal["from_settlements", "no_vat", "reverse_charge", "typed_rate"]


# ── T03a: Financials permissions ────────────────────────────────────────────


class FinancialsGrantResponse(BaseModel):
    """A single project-member financials permission grant."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    user_id: uuid.UUID
    granted_by: uuid.UUID | None = None
    granted_at: datetime


class FinancialsGrantListResponse(BaseModel):
    """Paginated-envelope listing of financials grants for a project."""

    items: list[FinancialsGrantResponse]
    total: int


class FinancialsStatusResponse(BaseModel):
    """Whether a user can see financial content on a project."""

    project_id: uuid.UUID
    user_id: uuid.UUID
    can_see_financials: bool


# ── Firm-wide catalogues: pm_activity & pm_area_kind ────────────────────────


class ActivityCreate(BaseModel):
    """Create a firm-wide activity catalogue node."""

    code: str = Field(..., min_length=1, max_length=50)
    name: str = Field(..., min_length=1, max_length=255)
    parent_id: uuid.UUID | None = None
    sort_order: int = 0
    is_active: bool = True

    @field_validator("code", "name")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Must not be blank")
        return cleaned


class ActivityRename(BaseModel):
    """Rename or re-code an activity in place while preserving its permanent ID."""

    code: str | None = Field(default=None, min_length=1, max_length=50)
    name: str | None = Field(default=None, min_length=1, max_length=255)
    parent_id: uuid.UUID | None = None
    update_parent: bool = False
    sort_order: int | None = None
    is_active: bool | None = None

    @field_validator("code", "name")
    @classmethod
    def _strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Must not be blank")
        return cleaned


class ActivitySplitTarget(BaseModel):
    """One replacement activity created when splitting an existing activity."""

    code: str = Field(..., min_length=1, max_length=50)
    name: str = Field(..., min_length=1, max_length=255)
    parent_id: uuid.UUID | None = None
    sort_order: int | None = None

    @field_validator("code", "name")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Must not be blank")
        return cleaned


class ActivitySplitRequest(BaseModel):
    """Split an active activity into two or more new activities."""

    targets: list[ActivitySplitTarget] = Field(..., min_length=2)


class ActivityResponse(BaseModel):
    """Serialized ``pm_activity`` record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str
    parent_id: uuid.UUID | None = None
    sort_order: int
    is_active: bool
    replaced_by: list[str] | None = None
    created_at: datetime
    updated_at: datetime


class ActivityListResponse(BaseModel):
    """Envelope listing of activities."""

    items: list[ActivityResponse]
    total: int


class ActivitySplitResponse(BaseModel):
    """Result of splitting an activity into replacement activities."""

    replaced: ActivityResponse
    created: list[ActivityResponse]


ActivityPasteIssueKind = Literal[
    "blank_code",
    "blank_name",
    "invalid_columns",
    "duplicate_in_paste",
    "exists_active",
    "unknown_parent",
    "parent_cycle",
    "parent_has_error",
]


class ActivityPasteRowInput(BaseModel):
    """Structured row input for previewing or committing pasted activities."""

    row_index: int | None = None
    code: str = ""
    name: str = ""
    parent_code: str | None = None


class ActivityPasteIssue(BaseModel):
    """A single validation finding on a pasted activity row."""

    kind: ActivityPasteIssueKind
    message: str
    related_code: str | None = None


class ActivityPastePreviewRow(BaseModel):
    """One row returned by the paste preview (held for correction if invalid, never dropped)."""

    row_index: int
    code: str
    name: str
    parent_code: str | None = None
    depth: int = 0
    valid: bool
    issues: list[ActivityPasteIssue] = Field(default_factory=list)


class ActivityPasteRequest(BaseModel):
    """Tab-separated text or edited preview rows to validate or commit."""

    text: str | None = None
    rows: list[ActivityPasteRowInput] | None = None
    has_header: bool = False

    @model_validator(mode="after")
    def _validate_input_mode(self) -> ActivityPasteRequest:
        if (self.text is None) == (self.rows is None):
            raise ValueError("Specify exactly one of text or rows")
        return self


class ActivityPastePreviewResponse(BaseModel):
    """Preview of a pasted activity catalogue with all rows and validation flags."""

    rows: list[ActivityPastePreviewRow]
    total_rows: int
    valid_count: int
    error_count: int
    can_commit: bool


class ActivityPasteCommitResponse(BaseModel):
    """Activities created by committing a validated paste batch."""

    items: list[ActivityResponse]
    total: int


class ActivityReorderRequest(BaseModel):
    """New display order for a list of activities (typically siblings under one parent)."""

    ordered_ids: list[uuid.UUID] = Field(..., min_length=1)


class AreaKindReorderRequest(BaseModel):
    """New display order for firm-wide area kinds."""

    ordered_ids: list[uuid.UUID] = Field(..., min_length=1)


class AreaKindCreate(BaseModel):
    """Create a firm-wide area kind."""

    code: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=200)
    name_en: str | None = Field(default=None, max_length=200)
    sort_order: int = 0
    is_active: bool = True
    is_default_rzp: bool = False

    @field_validator("code", "name")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Must not be blank")
        return cleaned


class AreaKindUpdate(BaseModel):
    """Update a firm-wide area kind."""

    code: str | None = Field(default=None, min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    name_en: str | None = Field(default=None, max_length=200)
    sort_order: int | None = None
    is_active: bool | None = None
    is_default_rzp: bool | None = None


class AreaKindResponse(BaseModel):
    """Serialized ``pm_area_kind`` record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str
    name_en: str | None = None
    sort_order: int
    is_active: bool
    is_default_rzp: bool
    created_at: datetime
    updated_at: datetime


class AreaKindListResponse(BaseModel):
    """Envelope listing of area kinds."""

    items: list[AreaKindResponse]
    total: int


# ── Project areas & settings ────────────────────────────────────────────────


class ProjectAreaCreate(BaseModel):
    """Create a project area entry in m2."""

    area_kind_id: uuid.UUID
    label: str = Field(default="", max_length=200)
    area_m2: Decimal = Field(..., ge=Decimal("0"))


class ProjectAreaUpdate(BaseModel):
    """Update a project area entry."""

    area_kind_id: uuid.UUID | None = None
    label: str | None = Field(default=None, max_length=200)
    area_m2: Decimal | None = Field(default=None, ge=Decimal("0"))


class ProjectAreaResponse(BaseModel):
    """Serialized ``pm_project_area`` record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    area_kind_id: uuid.UUID
    label: str
    area_m2: Decimal
    created_at: datetime
    updated_at: datetime


class ProjectAreaListResponse(BaseModel):
    """Envelope listing of project areas."""

    items: list[ProjectAreaResponse]
    total: int


class ProjectSettingsUpsert(BaseModel):
    """Create or update PM Control settings for a project."""

    currency: str = Field(default="EUR", min_length=3, max_length=3)
    rzp_area_kind_id: uuid.UUID | None = None
    building_type_tag: str | None = Field(default=None, max_length=100)
    start_date: date | None = None
    end_date: date | None = None
    is_complete: bool = False

    @field_validator("currency")
    @classmethod
    def _upper_currency(cls, value: str) -> str:
        return value.strip().upper()


class ProjectSettingsResponse(BaseModel):
    """Serialized ``pm_project_settings`` record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    currency: str
    rzp_area_kind_id: uuid.UUID | None = None
    building_type_tag: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    is_complete: bool
    created_at: datetime
    updated_at: datetime


# ── Budgets ─────────────────────────────────────────────────────────────────


class BudgetVersionCreate(BaseModel):
    """Create a draft budget version."""

    name: str = Field(..., min_length=1, max_length=200)
    kind: BudgetVersionKind = "preliminary"
    created_from_version_id: uuid.UUID | None = None
    created_from_reference_project_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _validate_source(self) -> BudgetVersionCreate:
        if self.created_from_version_id is not None and self.created_from_reference_project_id is not None:
            raise ValueError("Specify at most one of created_from_version_id or created_from_reference_project_id")
        return self


class BudgetVersionUpdate(BaseModel):
    """Update draft budget version metadata."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    kind: BudgetVersionKind | None = None


class BudgetVersionRecalculateRequest(BaseModel):
    """Create a new draft recalculated from current project areas."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    kind: BudgetVersionKind | None = None


class BudgetVersionResponse(BaseModel):
    """Serialized ``pm_budget_version`` record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    kind: BudgetVersionKind
    status: BudgetVersionStatus
    approved_by: uuid.UUID | None = None
    approved_at: datetime | None = None
    rzp_area_at_approval: Decimal | None = None
    created_from_version_id: uuid.UUID | None = None
    created_from_reference_project_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


class BudgetVersionListResponse(BaseModel):
    """Envelope listing of budget versions."""

    items: list[BudgetVersionResponse]
    total: int


class BudgetLineCreate(BaseModel):
    """Create a budget line on a draft budget version."""

    activity_id: uuid.UUID
    label: str = Field(default="", max_length=255)
    sort_order: int = 0
    basis_type: BudgetLineBasisType = "area_kinds"
    basis_area_kind_ids: list[uuid.UUID] = Field(default_factory=list)
    basis_quantity: Decimal | None = None
    basis_unit: str | None = Field(default=None, max_length=40)
    rate: Decimal | None = None
    typed_amount: Decimal | None = None
    rate_source_type: RateSourceType | None = None
    rate_source_id: uuid.UUID | None = None
    rate_source_label: str | None = Field(default=None, max_length=255)
    source_rate: Decimal | None = None
    note: str = ""

    @model_validator(mode="after")
    def _validate_basis(self) -> BudgetLineCreate:
        if self.basis_type == "area_kinds":
            if not self.basis_area_kind_ids:
                raise ValueError("basis_area_kind_ids is required when basis_type is 'area_kinds'")
        elif self.basis_type == "quantity" and self.basis_quantity is None:
            raise ValueError("basis_quantity is required when basis_type is 'quantity'")
        return self


class BudgetLineUpdate(BaseModel):
    """Update a budget line on a draft budget version."""

    activity_id: uuid.UUID | None = None
    label: str | None = Field(default=None, max_length=255)
    sort_order: int | None = None
    basis_type: BudgetLineBasisType | None = None
    basis_area_kind_ids: list[uuid.UUID] | None = None
    basis_quantity: Decimal | None = None
    basis_unit: str | None = Field(default=None, max_length=40)
    rate: Decimal | None = None
    typed_amount: Decimal | None = None
    rate_source_type: RateSourceType | None = None
    rate_source_id: uuid.UUID | None = None
    rate_source_label: str | None = Field(default=None, max_length=255)
    source_rate: Decimal | None = None
    note: str | None = None


class BudgetLineResponse(BaseModel):
    """Serialized ``pm_budget_line`` record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    version_id: uuid.UUID
    activity_id: uuid.UUID
    activity_code: str | None = None
    activity_name: str | None = None
    label: str
    sort_order: int
    basis_type: BudgetLineBasisType
    basis_area_kind_ids: list[str]
    basis_quantity: Decimal | None = None
    basis_unit: str | None = None
    basis_quantity_at_approval: Decimal | None = None
    rate: Decimal | None = None
    typed_amount: Decimal | None = None
    rate_source_type: str | None = None
    rate_source_id: uuid.UUID | None = None
    rate_source_label: str | None = None
    source_rate: Decimal | None = None
    note: str
    created_at: datetime
    updated_at: datetime


class BudgetLineListResponse(BaseModel):
    """Envelope listing of budget lines."""

    items: list[BudgetLineResponse]
    total: int


class ContingencyUpsert(BaseModel):
    """Set contingency percentage on a draft budget version."""

    percentage: Decimal = Field(..., ge=Decimal("0"))


class ContingencyResponse(BaseModel):
    """Serialized ``pm_contingency`` record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    version_id: uuid.UUID
    percentage: Decimal
    created_at: datetime
    updated_at: datetime


# ── Commercial records ──────────────────────────────────────────────────────


class CommitmentCreate(BaseModel):
    """Create a contract, award, or direct commitment."""

    kind: CommitmentKind = "contract"
    certification_mode: CertificationMode = "acts"
    number: str = Field(default="", max_length=100)
    commitment_date: date | None = None
    contragent_id: uuid.UUID | None = None
    pm_role: PMRole = "observer"
    value: Decimal = Decimal("0")
    currency: str = Field(default="EUR", min_length=3, max_length=3)
    supersedes_id: uuid.UUID | None = None
    status: RecordStatus = "draft"
    document_id: uuid.UUID | None = None
    payment_term_days: int = Field(default=30, ge=0)
    description: str = ""

    @field_validator("currency")
    @classmethod
    def _upper_currency(cls, value: str) -> str:
        return value.strip().upper()


class CommitmentUpdate(BaseModel):
    """Update a commitment."""

    kind: CommitmentKind | None = None
    certification_mode: CertificationMode | None = None
    number: str | None = Field(default=None, max_length=100)
    commitment_date: date | None = None
    contragent_id: uuid.UUID | None = None
    pm_role: PMRole | None = None
    value: Decimal | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    supersedes_id: uuid.UUID | None = None
    status: RecordStatus | None = None
    document_id: uuid.UUID | None = None
    payment_term_days: int | None = Field(default=None, ge=0)
    description: str | None = None


class CommitmentResponse(BaseModel):
    """Serialized ``pm_commitment`` record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    kind: CommitmentKind
    certification_mode: CertificationMode
    number: str
    commitment_date: date | None = None
    contragent_id: uuid.UUID | None = None
    pm_role: PMRole
    value: Decimal
    currency: str
    supersedes_id: uuid.UUID | None = None
    status: RecordStatus
    document_id: uuid.UUID | None = None
    payment_term_days: int
    description: str
    created_at: datetime
    updated_at: datetime


class CommitmentListResponse(BaseModel):
    """Envelope listing of commitments."""

    items: list[CommitmentResponse]
    total: int


class AllocationCreate(BaseModel):
    """Allocate a commitment, act, invoice or payment to an activity."""

    commitment_id: uuid.UUID | None = None
    act_id: uuid.UUID | None = None
    invoice_id: uuid.UUID | None = None
    payment_id: uuid.UUID | None = None
    activity_id: uuid.UUID
    budget_line_id: uuid.UUID | None = None
    amount: Decimal | None = None
    percentage: Decimal | None = None

    @model_validator(mode="after")
    def _validate_target_and_share(self) -> AllocationCreate:
        targets = sum(1 for v in (self.commitment_id, self.act_id, self.invoice_id, self.payment_id) if v is not None)
        if targets != 1:
            raise ValueError("Specify exactly one of commitment_id, act_id, invoice_id, or payment_id")
        if (self.amount is None) == (self.percentage is None):
            raise ValueError("Specify exactly one of amount or percentage")
        return self


class AllocationResponse(BaseModel):
    """Serialized ``pm_allocation`` record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    commitment_id: uuid.UUID | None = None
    act_id: uuid.UUID | None = None
    invoice_id: uuid.UUID | None = None
    payment_id: uuid.UUID | None = None
    activity_id: uuid.UUID
    budget_line_id: uuid.UUID | None = None
    amount: Decimal | None = None
    percentage: Decimal | None = None
    created_at: datetime
    updated_at: datetime


class AllocationListResponse(BaseModel):
    """Envelope listing of allocations."""

    items: list[AllocationResponse]
    total: int


class VariationCreate(BaseModel):
    """Create a variation order on a commitment."""

    number: str = Field(default="", max_length=100)
    amount: Decimal
    status: VariationStatus = "pending"
    include_in_forecast: bool = False
    description: str = ""
    document_id: uuid.UUID | None = None


class VariationUpdate(BaseModel):
    """Update a variation order."""

    number: str | None = Field(default=None, max_length=100)
    amount: Decimal | None = None
    status: VariationStatus | None = None
    include_in_forecast: bool | None = None
    description: str | None = None
    document_id: uuid.UUID | None = None


class VariationResponse(BaseModel):
    """Serialized ``pm_variation`` record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    commitment_id: uuid.UUID
    number: str
    amount: Decimal
    status: VariationStatus
    include_in_forecast: bool
    description: str
    document_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


class VariationListResponse(BaseModel):
    """Envelope listing of variations."""

    items: list[VariationResponse]
    total: int


class ActCreate(BaseModel):
    """Create an Act 19 cumulative progress protocol."""

    number: str = Field(default="", max_length=100)
    act_date: date
    period_start: date | None = None
    period_end: date | None = None
    period_label: str | None = Field(default=None, max_length=64)
    cumulative_value: Decimal
    retention: Decimal = Decimal("0")
    advance_recovery: Decimal = Decimal("0")
    is_opening: bool = False
    status: RecordStatus = "draft"
    document_id: uuid.UUID | None = None


class ActUpdate(BaseModel):
    """Update an Act 19 protocol."""

    number: str | None = Field(default=None, max_length=100)
    act_date: date | None = None
    period_start: date | None = None
    period_end: date | None = None
    period_label: str | None = Field(default=None, max_length=64)
    cumulative_value: Decimal | None = None
    retention: Decimal | None = None
    advance_recovery: Decimal | None = None
    is_opening: bool | None = None
    status: RecordStatus | None = None
    document_id: uuid.UUID | None = None


class ActResponse(BaseModel):
    """Serialized ``pm_act`` record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    commitment_id: uuid.UUID
    number: str
    act_date: date
    period_start: date | None = None
    period_end: date | None = None
    period_label: str | None = None
    cumulative_value: Decimal
    retention: Decimal
    advance_recovery: Decimal
    is_opening: bool
    status: RecordStatus
    document_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


class ActListResponse(BaseModel):
    """Envelope listing of acts."""

    items: list[ActResponse]
    total: int


class InvoiceCreate(BaseModel):
    """Create a commercial invoice or credit note."""

    commitment_id: uuid.UUID | None = None
    act_id: uuid.UUID | None = None
    number: str = Field(default="", max_length=100)
    invoice_date: date
    issuer_id: uuid.UUID | None = None
    recipient_id: uuid.UUID | None = None
    net: Decimal
    vat: Decimal = Decimal("0")
    currency: str = Field(default="EUR", min_length=3, max_length=3)
    is_credit_note: bool = False
    is_opening: bool = False
    status: RecordStatus = "draft"
    document_id: uuid.UUID | None = None

    @field_validator("currency")
    @classmethod
    def _upper_currency(cls, value: str) -> str:
        return value.strip().upper()


class InvoiceUpdate(BaseModel):
    """Update a commercial invoice."""

    commitment_id: uuid.UUID | None = None
    act_id: uuid.UUID | None = None
    number: str | None = Field(default=None, max_length=100)
    invoice_date: date | None = None
    issuer_id: uuid.UUID | None = None
    recipient_id: uuid.UUID | None = None
    net: Decimal | None = None
    vat: Decimal | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    is_credit_note: bool | None = None
    is_opening: bool | None = None
    status: RecordStatus | None = None
    document_id: uuid.UUID | None = None


class InvoiceResponse(BaseModel):
    """Serialized ``pm_invoice`` record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    commitment_id: uuid.UUID | None = None
    act_id: uuid.UUID | None = None
    number: str
    invoice_date: date
    issuer_id: uuid.UUID | None = None
    recipient_id: uuid.UUID | None = None
    net: Decimal
    vat: Decimal
    currency: str
    is_credit_note: bool
    is_opening: bool
    status: RecordStatus
    document_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


class InvoiceListResponse(BaseModel):
    """Envelope listing of invoices."""

    items: list[InvoiceResponse]
    total: int


class PaymentCreate(BaseModel):
    """Create a gross bank payment (always starts ``draft`` unless confirmed via service)."""

    commitment_id: uuid.UUID | None = None
    contragent_id: uuid.UUID | None = None
    payment_date: date
    gross: Decimal
    vat_treatment: VatTreatment | None = None
    typed_vat_rate: Decimal | None = Field(default=None, ge=Decimal("0"))
    currency: str = Field(default="EUR", min_length=3, max_length=3)
    is_advance: bool = False
    is_opening: bool = False
    document_id: uuid.UUID | None = None

    @field_validator("currency")
    @classmethod
    def _upper_currency(cls, value: str) -> str:
        return value.strip().upper()


class PaymentUpdate(BaseModel):
    """Update a draft payment before confirmation."""

    commitment_id: uuid.UUID | None = None
    contragent_id: uuid.UUID | None = None
    payment_date: date | None = None
    gross: Decimal | None = None
    vat_treatment: VatTreatment | None = None
    typed_vat_rate: Decimal | None = Field(default=None, ge=Decimal("0"))
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    is_advance: bool | None = None
    is_opening: bool | None = None
    document_id: uuid.UUID | None = None


class PaymentResponse(BaseModel):
    """Serialized ``pm_payment`` record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    commitment_id: uuid.UUID | None = None
    contragent_id: uuid.UUID | None = None
    payment_date: date
    gross: Decimal
    net: Decimal | None = None
    vat: Decimal | None = None
    vat_treatment: VatTreatment | None = None
    typed_vat_rate: Decimal | None = None
    currency: str
    is_advance: bool
    is_opening: bool
    status: RecordStatus
    document_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


class PaymentListResponse(BaseModel):
    """Envelope listing of payments."""

    items: list[PaymentResponse]
    total: int


class SettlementCreate(BaseModel):
    """Link a gross payment share to an act or an invoice."""

    act_id: uuid.UUID | None = None
    invoice_id: uuid.UUID | None = None
    amount: Decimal

    @model_validator(mode="after")
    def _validate_target(self) -> SettlementCreate:
        if (self.act_id is None) == (self.invoice_id is None):
            raise ValueError("Specify exactly one of act_id or invoice_id")
        return self


class SettlementResponse(BaseModel):
    """Serialized ``pm_settlement`` record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    payment_id: uuid.UUID
    act_id: uuid.UUID | None = None
    invoice_id: uuid.UUID | None = None
    amount: Decimal
    created_at: datetime
    updated_at: datetime


class SettlementListResponse(BaseModel):
    """Envelope listing of settlements."""

    items: list[SettlementResponse]
    total: int


# ── Estimates & notes ───────────────────────────────────────────────────────


class EstimateCreate(BaseModel):
    """Create an estimate for uncontracted work."""

    activity_id: uuid.UUID
    amount: Decimal
    currency: str = Field(default="EUR", min_length=3, max_length=3)
    note: str = ""

    @field_validator("currency")
    @classmethod
    def _upper_currency(cls, value: str) -> str:
        return value.strip().upper()


class EstimateUpdate(BaseModel):
    """Update an estimate."""

    amount: Decimal | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    note: str | None = None


class EstimateResponse(BaseModel):
    """Serialized ``pm_estimate`` record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    activity_id: uuid.UUID
    amount: Decimal
    currency: str
    note: str
    created_at: datetime
    updated_at: datetime


class EstimateListResponse(BaseModel):
    """Envelope listing of estimates."""

    items: list[EstimateResponse]
    total: int


class CodeNoteCreate(BaseModel):
    """Create a note on a project activity."""

    activity_id: uuid.UUID
    text: str = Field(..., min_length=1)
    noted_at: datetime | None = None


class CodeNoteResponse(BaseModel):
    """Serialized ``pm_code_note`` record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    activity_id: uuid.UUID
    text: str
    author_id: uuid.UUID | None = None
    noted_at: datetime
    created_at: datetime
    updated_at: datetime


class CodeNoteListResponse(BaseModel):
    """Envelope listing of activity notes."""

    items: list[CodeNoteResponse]
    total: int


# ── Reference projects ──────────────────────────────────────────────────────


class ReferenceProjectCreate(BaseModel):
    """Create a reference project for rate benchmarking."""

    name: str = Field(..., min_length=1, max_length=255)
    year: int | None = None
    building_type_tag: str | None = Field(default=None, max_length=100)
    rzp_area_kind_id: uuid.UUID | None = None
    currency: str = Field(default="EUR", min_length=3, max_length=3)
    notes: str = ""

    @field_validator("currency")
    @classmethod
    def _upper_currency(cls, value: str) -> str:
        return value.strip().upper()


class ReferenceProjectResponse(BaseModel):
    """Serialized ``pm_reference_project`` record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    year: int | None = None
    building_type_tag: str | None = None
    rzp_area_kind_id: uuid.UUID | None = None
    currency: str
    notes: str
    created_at: datetime
    updated_at: datetime


class ReferenceProjectListResponse(BaseModel):
    """Envelope listing of reference projects."""

    items: list[ReferenceProjectResponse]
    total: int


class ReferenceAreaUpsert(BaseModel):
    """Create or update a reference project area entry."""

    area_kind_id: uuid.UUID
    area_m2: Decimal = Field(..., ge=Decimal("0"))


class ReferenceAreaResponse(BaseModel):
    """Serialized ``pm_reference_area`` record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    reference_project_id: uuid.UUID
    area_kind_id: uuid.UUID
    area_m2: Decimal
    created_at: datetime
    updated_at: datetime


class ReferenceAreaListResponse(BaseModel):
    """Envelope listing of reference project areas."""

    items: list[ReferenceAreaResponse]
    total: int


class ReferenceRateCreate(BaseModel):
    """Create a reference rate or amount for an activity."""

    activity_id: uuid.UUID
    label: str = Field(default="", max_length=255)
    basis_type: BudgetLineBasisType = "area_kinds"
    basis_area_kind_ids: list[uuid.UUID] = Field(default_factory=list)
    basis_unit: str | None = Field(default=None, max_length=40)
    rate: Decimal | None = None
    amount: Decimal | None = None
    currency: str = Field(default="EUR", min_length=3, max_length=3)
    note: str = ""

    @field_validator("currency")
    @classmethod
    def _upper_currency(cls, value: str) -> str:
        return value.strip().upper()

    @model_validator(mode="after")
    def _validate_rate_or_amount(self) -> ReferenceRateCreate:
        if self.rate is None and self.amount is None:
            raise ValueError("Specify at least one of rate or amount")
        return self


class ReferenceRateResponse(BaseModel):
    """Serialized ``pm_reference_rate`` record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    reference_project_id: uuid.UUID
    activity_id: uuid.UUID
    label: str
    basis_type: BudgetLineBasisType
    basis_area_kind_ids: list[str]
    basis_unit: str | None = None
    rate: Decimal | None = None
    amount: Decimal | None = None
    currency: str
    note: str
    created_at: datetime
    updated_at: datetime


class ReferenceRateListResponse(BaseModel):
    """Envelope listing of reference rates."""

    items: list[ReferenceRateResponse]
    total: int


# ── Contragent EIK index ────────────────────────────────────────────────────


class ContragentEIKCreate(BaseModel):
    """Register a Bulgarian EIK against an existing Contact."""

    eik: str = Field(..., min_length=1, max_length=32)
    contact_id: uuid.UUID


class ContragentEIKResponse(BaseModel):
    """Serialized ``pm_contragent_eik`` record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    eik: str
    contact_id: uuid.UUID
    created_at: datetime
    updated_at: datetime


class ContragentEIKListResponse(BaseModel):
    """Envelope listing of registered contragent EIK mappings."""

    items: list[ContragentEIKResponse]
    total: int
