"""Request and response bodies of the payment-request API, and the project profile shape."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# ── Project profile ──────────────────────────────────────────────────────────


class Party(BaseModel):
    name: str = ""
    eik: str = ""

    @field_validator("eik")
    @classmethod
    def _digits(cls, value: str) -> str:
        return "".join(ch for ch in value if ch.isdigit())


class Approver(BaseModel):
    role: Literal["prepared", "checked", "approved"] = "approved"
    name: str = ""
    title: str = ""


class BudgetCode(BaseModel):
    code: str
    activity: str = ""


class SupplierContract(BaseModel):
    supplier_eik: str
    supplier_name: str = ""
    contract: str = ""
    budget_code: str = ""
    payment_type: str = ""


class PaymentType(BaseModel):
    code: str
    label: str = ""
    #: The register treats this payment type without VAT. Only supported once
    #: an administrator verified the rule on the template (``verified``).
    vat_exempt: bool = False
    verified: bool = False


class MoneyConfig(BaseModel):
    currency: Literal["EUR"] = "EUR"
    vat_rate: str = "20"
    rounding_places: int = Field(default=2, ge=0, le=4)
    tolerance: str = "0.01"


class DocumentsConfig(BaseModel):
    cover_template: Literal["standard_v1"] = "standard_v1"
    title: str = "ИСКАНЕ ЗА ПЛАЩАНЕ"
    attachment_order: list[str] = Field(
        default_factory=lambda: [
            "invoice",
            "invoice_continuation",
            "protocol",
            "handwritten_version",
            "settlement_22",
            "supporting",
        ]
    )
    output_name: str = "{number} {supplier} {invoice}"


class NumberingConfig(BaseModel):
    """How the ERP numbers a project's requests: the next number of ``series``,
    reserved in a database transaction, shown with ``prefix`` and padded to
    ``width`` digits (0 = no padding)."""

    series: str = ""
    prefix: str = ""
    start_at: int = Field(default=1, ge=1)
    width: int = Field(default=0, ge=0, le=10)


class ProfileConfig(BaseModel):
    """What a project may add to its requests: cover title, approvers, lists to pick from.

    Nothing here is required. A project without a stored profile works with
    these defaults, and keys of older profiles that no longer exist (the
    register layout) are ignored.
    """

    model_config = ConfigDict(extra="ignore", populate_by_name=True, serialize_by_alias=True)

    display_name: str = ""
    clients: list[Party] = Field(default_factory=list)
    subprojects: list[str] = Field(default_factory=list)
    manager: str = ""
    requesters: list[str] = Field(default_factory=list)
    default_requester: str = ""
    approvers: list[Approver] = Field(default_factory=list)
    budget_codes: list[BudgetCode] = Field(default_factory=list)
    supplier_contracts: list[SupplierContract] = Field(default_factory=list)
    payment_types: list[PaymentType] = Field(default_factory=list)
    money: MoneyConfig = Field(default_factory=MoneyConfig)
    documents: DocumentsConfig = Field(default_factory=DocumentsConfig)
    numbering: NumberingConfig = Field(default_factory=NumberingConfig)


class ProjectItem(BaseModel):
    project_id: uuid.UUID
    project_name: str = ""


class ProjectListResponse(BaseModel):
    items: list[ProjectItem]
    total: int


class StatusResponse(BaseModel):
    enabled: bool
    extraction_available: bool
    extraction_reason: str = ""
    external_processing: bool
    key_configured: bool
    model: str
    is_admin: bool
    max_files: int
    max_pages: int
    max_file_mb: int


# ── Batches ──────────────────────────────────────────────────────────────────


class PageState(BaseModel):
    page_id: str
    file_index: int
    page_index: int
    file_name: str = ""
    width: float = 0
    height: float = 0
    doc_type: str = ""
    rotation_suggested: int = 0
    request_id: uuid.UUID | None = None
    state: str = "held"
    reason: str = ""
    candidates: list[uuid.UUID] = Field(default_factory=list)
    has_preview: bool = False


class BatchFile(BaseModel):
    file_index: int
    name: str
    sha256: str
    page_count: int
    size: int


class RequestSummary(BaseModel):
    id: uuid.UUID
    packet_index: int
    status: str
    supplier_name: str
    invoice_number: str
    payable: Decimal | None
    currency: str
    number_display: str | None
    draft_reference: str
    blockers: int
    review_flags: list[str]


class BatchResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    project_name: str = ""
    status: str
    stage: str
    progress: int
    attempt: int
    extraction: str
    error_code: str | None = None
    safe_error: str | None = None
    files: list[BatchFile] = Field(default_factory=list)
    pages: list[PageState] = Field(default_factory=list)
    requests: list[RequestSummary] = Field(default_factory=list)
    warnings: list[dict[str, Any]] = Field(default_factory=list)
    usage: dict[str, Any] = Field(default_factory=dict)
    export: dict[str, Any] = Field(default_factory=dict)
    created_by: uuid.UUID | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class BatchListItem(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    project_name: str = ""
    status: str
    stage: str
    progress: int
    file_names: list[str]
    requests: int
    created_at: datetime | None = None


class BatchListResponse(BaseModel):
    items: list[BatchListItem]
    total: int
    offset: int
    limit: int


class AssignPageBody(BaseModel):
    request_id: uuid.UUID | None = None
    state: Literal["included", "held", "excluded"] = "included"
    reason: str = ""


# ── Requests ─────────────────────────────────────────────────────────────────


class FieldEdit(BaseModel):
    """One edit to a field. Money takes ``value`` or ``state`` (``absent`` / ``unknown``)."""

    value: str | None = None
    state: Literal["known", "absent", "unknown"] | None = None
    note: str = ""


class AdjustmentEdit(BaseModel):
    label: str = Field(default="", max_length=200)
    amount: str


class PageEdit(BaseModel):
    page_id: str
    state: Literal["included", "excluded"] = "included"
    reason: str = ""
    rotation: Literal[0, 90, 180, 270] = 0


class ResolutionEdit(BaseModel):
    id: str
    note: str = Field(min_length=3, max_length=500)


class RequestUpdate(BaseModel):
    expected_version: int
    fields: dict[str, FieldEdit] = Field(default_factory=dict)
    adjustments: list[AdjustmentEdit] | None = None
    pages: list[PageEdit] | None = None
    resolutions: list[ResolutionEdit] = Field(default_factory=list)
    notes: str | None = Field(default=None, max_length=4000)


class ConfirmBody(BaseModel):
    expected_version: int
    idempotency_key: str = Field(min_length=8, max_length=80)


class OutputState(BaseModel):
    status: str = "pending"
    error: str | None = None
    error_code: str | None = None
    at: str | None = None
    label: str | None = None


class RequestResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    project_name: str = ""
    batch_id: uuid.UUID | None
    profile_version: int
    packet_index: int
    status: str
    review_flags: list[str]
    series: str
    number: int | None
    number_display: str | None
    draft_reference: str
    supplier_name: str
    supplier_eik: str
    invoice_number: str
    invoice_date: str
    currency: str
    payable: Decimal | None
    fields: dict[str, Any]
    disagreements: list[dict[str, Any]]
    blockers: list[dict[str, Any]]
    #: Noticed by the readings, shown to look at; they never hold "Generate" up.
    warnings: list[dict[str, Any]] = Field(default_factory=list)
    corrections: list[dict[str, Any]]
    pages: list[dict[str, Any]]
    notes: str
    row_version: int
    issue_version: int
    issued_at: datetime | None
    issued_by: uuid.UUID | None
    outputs: dict[str, OutputState]
    signed_covers: list[dict[str, Any]]
    created_by: uuid.UUID | None
    created_at: datetime | None
    updated_at: datetime | None


class RegisterItem(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    project_name: str = ""
    number_display: str | None
    draft_reference: str
    invoice_number: str
    invoice_date: str
    supplier_name: str
    payable: Decimal | None
    currency: str
    status: str
    issued_at: datetime | None
    created_at: datetime | None
    created_by: uuid.UUID | None
    created_by_name: str = ""
    has_pdf: bool


class RegisterListResponse(BaseModel):
    items: list[RegisterItem]
    total: int
    offset: int
    limit: int


class SignedCoverAccept(BaseModel):
    confirm_match: bool


class ExportResponse(BaseModel):
    batch_id: uuid.UUID
    requests: int
    zip_ready: bool


class SelfTestResponse(BaseModel):
    ok: bool
    model: str
    duration_ms: int = 0
    error_code: str | None = None
    message: str = ""
