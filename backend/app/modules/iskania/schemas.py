"""Request and response bodies of the payment-request API, and the project profile shape."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_COLUMN = re.compile(r"^[A-Z]{1,3}$")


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


class RegisterConfig(BaseModel):
    """How the register workbook is laid out, and which cells this module may write.

    ``columns`` maps a request field to a column letter. Only mapped fields are
    written, never a column listed in ``formula_columns``. ``mapping_verified``
    is set by an administrator after checking a sample copy in desktop Excel;
    until then the official export of this profile is blocked and the draft is
    kept.
    """

    worksheet: str = ""
    header_row: int = Field(default=0, ge=0)
    header_fingerprint: dict[str, str] = Field(default_factory=dict)
    first_row: int = Field(default=2, ge=1)
    last_row: int = Field(default=1000, ge=1)
    columns: dict[str, str] = Field(default_factory=dict)
    formula_columns: list[str] = Field(default_factory=list)
    signs: dict[str, int] = Field(default_factory=dict)
    work_amount_multiplier: str = "1"
    mapping_verified: bool = False
    live_approved: bool = False
    #: Live mode: where the official workbook lives with the publisher.
    publish_path: str = ""

    @field_validator("columns")
    @classmethod
    def _letters(cls, value: dict[str, str]) -> dict[str, str]:
        out: dict[str, str] = {}
        for key, col in value.items():
            col = (col or "").strip().upper()
            if not col:
                continue
            if not _COLUMN.match(col):
                raise ValueError(f"column for {key!r} must be letters like 'A' or 'AB'")
            out[key] = col
        return out

    @field_validator("formula_columns")
    @classmethod
    def _formula_letters(cls, value: list[str]) -> list[str]:
        out = [c.strip().upper() for c in value if c and c.strip()]
        for col in out:
            if not _COLUMN.match(col):
                raise ValueError("formula columns must be letters like 'J'")
        return out

    @field_validator("signs")
    @classmethod
    def _signs(cls, value: dict[str, int]) -> dict[str, int]:
        for key, sign in value.items():
            if sign not in (1, -1):
                raise ValueError(f"sign for {key!r} must be 1 or -1")
        return value

    @model_validator(mode="after")
    def _no_overlap(self) -> RegisterConfig:
        clash = sorted(set(self.columns.values()) & set(self.formula_columns))
        if clash:
            raise ValueError(f"columns {clash} are both written and protected as formulas")
        if self.last_row < self.first_row:
            raise ValueError("last_row must not be before first_row")
        return self


class NumberingConfig(BaseModel):
    """Who gives requests their numbers.

    ``test``: the ERP gives test numbers with ``test_prefix`` (always used in
    copy mode). ``erp``: the ERP reserves the next number of ``series`` in a
    database transaction. ``manual``: a registrar types the number when
    confirming, and the database refuses a duplicate.
    """

    mode: Literal["test", "erp", "manual"] = "test"
    series: str = ""
    prefix: str = ""
    test_prefix: str = "ТЕСТ-"
    start_at: int = Field(default=1, ge=1)
    width: int = Field(default=0, ge=0, le=10)


class ProfileConfig(BaseModel):
    """A project's configuration. Stored as JSON with the key ``register`` for the workbook layout."""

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
    # ``register`` is a BaseModel attribute name, so the field is named
    # differently and keeps ``register`` as its JSON key.
    register_layout: RegisterConfig = Field(default_factory=RegisterConfig, alias="register")
    numbering: NumberingConfig = Field(default_factory=NumberingConfig)


class ProfileUpdate(BaseModel):
    config: ProfileConfig
    note: str = ""


class ProfileResponse(BaseModel):
    project_id: uuid.UUID
    project_name: str = ""
    version: int = 0
    enabled: bool = False
    verified: bool = False
    usable: bool = False
    config: ProfileConfig = Field(default_factory=ProfileConfig)
    template_filename: str | None = None
    has_template: bool = False
    has_logo: bool = False
    verification: dict[str, Any] = Field(default_factory=dict)
    verified_at: datetime | None = None
    readiness: list[str] = Field(default_factory=list)
    updated_at: datetime | None = None


class ProfileListResponse(BaseModel):
    items: list[ProfileResponse]
    total: int
    offset: int = 0
    limit: int = 500


class EnableBody(BaseModel):
    enabled: bool


class VerifyBody(BaseModel):
    note: str = ""
    excel_checked: bool = False
    mapping_verified: bool = False


class StatusResponse(BaseModel):
    enabled: bool
    extraction_available: bool
    extraction_reason: str = ""
    external_processing: bool
    key_configured: bool
    model: str
    register_mode: str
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
    #: Only for manual numbering: the number the registrar gives this request.
    manual_number: int | None = Field(default=None, ge=1)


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
    corrections: list[dict[str, Any]]
    pages: list[dict[str, Any]]
    notes: str
    row_version: int
    issue_version: int
    issued_at: datetime | None
    issued_by: uuid.UUID | None
    outputs: dict[str, OutputState]
    signed_covers: list[dict[str, Any]]
    register_row: int | None
    register_revision: int | None
    register_mode: str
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
    has_excel: bool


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
    workbook_ready: bool
    workbook_error: str | None = None


class SelfTestResponse(BaseModel):
    ok: bool
    model: str
    duration_ms: int = 0
    error_code: str | None = None
    message: str = ""
