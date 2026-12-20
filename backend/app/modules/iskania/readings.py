"""What the model is asked to return, as JSON Schema for the API and Pydantic for us.

Each reading is described twice on purpose. The JSON Schema goes to the API as
``output_config.format`` so the response is constrained to that shape; the
Pydantic model validates the answer again on our side, because a schema the
provider enforces is still not a check we ran. The schemas are hand-written
rather than generated from the models: the provider accepts a subset of JSON
Schema (every object closed, no numeric bounds, few union types), and a
generated schema drifts into keywords it refuses.

No union types are used at all. A value that may be missing is a string that
may be empty, paired with a ``presence`` that says why: ``present``, ``absent``
(the document says there is none) or ``unreadable``. That keeps "zero" and
"could not read it" apart, which is the whole point of :mod:`money`.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

from app.modules.iskania.money import Amount, parse_amount_text

DOC_TYPES = (
    "invoice",
    "invoice_continuation",
    "credit_note",
    "protocol",
    "settlement_22",
    "handwritten_version",
    "existing_cover",
    "supporting",
    "unknown",
)

Presence = Literal["present", "absent", "unreadable"]
DocType = Literal[
    "invoice",
    "invoice_continuation",
    "credit_note",
    "protocol",
    "settlement_22",
    "handwritten_version",
    "existing_cover",
    "supporting",
    "unknown",
]


# ── JSON Schemas sent to the API ─────────────────────────────────────────────

_PRESENCE = {"type": "string", "enum": ["present", "absent", "unreadable"]}

_MONEY_ON_PAGE = {
    "type": "object",
    "properties": {
        "value": {
            "type": "string",
            "description": "Amount exactly as printed, digits and separators only; empty if none",
        },
        "presence": _PRESENCE,
        "location": {"type": "string", "description": "Where on the page: row or label next to the value"},
    },
    "required": ["value", "presence", "location"],
    "additionalProperties": False,
}

_MONEY_WITH_PAGE = {
    "type": "object",
    "properties": {
        "value": {
            "type": "string",
            "description": "Amount exactly as printed, digits and separators only; empty if none",
        },
        "presence": _PRESENCE,
        "page_id": {"type": "string", "description": "Id of the page the value was read from; empty if absent"},
        "location": {"type": "string", "description": "Row, column or label next to the value"},
    },
    "required": ["value", "presence", "page_id", "location"],
    "additionalProperties": False,
}

READ_A_SCHEMA: dict[str, Any] = {
    "type": "object",
    "$defs": {"money": _MONEY_ON_PAGE},
    "properties": {
        "pages": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "page_id": {"type": "string"},
                    "doc_type": {"type": "string", "enum": list(DOC_TYPES)},
                    "rotation": {"type": "integer", "enum": [0, 90, 180, 270]},
                    "doc_number": {"type": "string"},
                    "continues_doc_number": {"type": "string"},
                    "refers_to_numbers": {"type": "array", "items": {"type": "string"}},
                    "supplier_name": {"type": "string"},
                    "supplier_eik": {"type": "string"},
                    "client_name": {"type": "string"},
                    "client_eik": {"type": "string"},
                    "issue_date": {"type": "string"},
                    "service_date": {"type": "string"},
                    "period_from": {"type": "string"},
                    "period_to": {"type": "string"},
                    "description": {"type": "string"},
                    "currency": {"type": "string"},
                    "vat_rate": {"type": "string"},
                    "is_corrected_version": {"type": "boolean"},
                    "has_handwritten_amendments": {"type": "boolean"},
                    "has_signature": {"type": "boolean"},
                    "tax_base": {"$ref": "#/$defs/money"},
                    "vat": {"$ref": "#/$defs/money"},
                    "gross": {"$ref": "#/$defs/money"},
                    "payable": {"$ref": "#/$defs/money"},
                    "cover_refs": {"type": "array", "items": {"type": "string"}},
                    "notes": {"type": "string"},
                    "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                },
                "required": [
                    "page_id",
                    "doc_type",
                    "rotation",
                    "doc_number",
                    "continues_doc_number",
                    "refers_to_numbers",
                    "supplier_name",
                    "supplier_eik",
                    "client_name",
                    "client_eik",
                    "issue_date",
                    "service_date",
                    "period_from",
                    "period_to",
                    "description",
                    "currency",
                    "vat_rate",
                    "is_corrected_version",
                    "has_handwritten_amendments",
                    "has_signature",
                    "tax_base",
                    "vat",
                    "gross",
                    "payable",
                    "cover_refs",
                    "notes",
                    "confidence",
                ],
                "additionalProperties": False,
            },
        }
    },
    "required": ["pages"],
    "additionalProperties": False,
}

READ_B_SCHEMA: dict[str, Any] = {
    "type": "object",
    "$defs": {"money": _MONEY_WITH_PAGE},
    "properties": {
        "currency": {"type": "string"},
        "vat_rate": {"type": "string"},
        "work_gross": {"$ref": "#/$defs/money"},
        "discount": {"$ref": "#/$defs/money"},
        "work_amount": {"$ref": "#/$defs/money"},
        "advance_applied": {"$ref": "#/$defs/money"},
        "tax_base": {"$ref": "#/$defs/money"},
        "vat": {"$ref": "#/$defs/money"},
        "invoice_gross": {"$ref": "#/$defs/money"},
        "retention": {"$ref": "#/$defs/money"},
        "explicit_payable": {"$ref": "#/$defs/money"},
        "other_adjustments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "label": {"type": "string"},
                    "amount": {"type": "string", "description": "Signed: negative for a penalty, positive for a bonus"},
                    "page_id": {"type": "string"},
                    "location": {"type": "string"},
                },
                "required": ["label", "amount", "page_id", "location"],
                "additionalProperties": False,
            },
        },
        "retention_already_deducted_in_gross": {"type": "boolean"},
        "discount_already_in_work_amount": {"type": "boolean"},
        "corrected_versions_counted_once": {"type": "boolean"},
        "concerns": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "currency",
        "vat_rate",
        "work_gross",
        "discount",
        "work_amount",
        "advance_applied",
        "tax_base",
        "vat",
        "invoice_gross",
        "retention",
        "explicit_payable",
        "other_adjustments",
        "retention_already_deducted_in_gross",
        "discount_already_in_work_amount",
        "corrected_versions_counted_once",
        "concerns",
    ],
    "additionalProperties": False,
}

SIGNED_COVER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "is_payment_request_cover": {"type": "boolean"},
        "request_number": {"type": "string"},
        "project_name": {"type": "string"},
        "invoice_number": {"type": "string"},
        "payable": {"type": "string"},
        "currency": {"type": "string"},
        "verification_code": {"type": "string"},
        "has_handwritten_signature": {"type": "boolean"},
    },
    "required": [
        "is_payment_request_cover",
        "request_number",
        "project_name",
        "invoice_number",
        "payable",
        "currency",
        "verification_code",
        "has_handwritten_signature",
    ],
    "additionalProperties": False,
}


# ── Pydantic models we validate the answers with ─────────────────────────────


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


CleanStr = Annotated[str, BeforeValidator(_clean)]


class MoneyOnPage(_Strict):
    value: CleanStr = ""
    presence: Presence
    location: CleanStr = ""

    def amount(self) -> Amount:
        return to_amount(self.value, self.presence)


class MoneyWithPage(MoneyOnPage):
    page_id: CleanStr = ""


def to_amount(value: str, presence: str) -> Amount:
    """Turn a read value into an :class:`Amount`. A present value that does not parse is unknown."""
    if presence == "absent":
        return Amount.absent()
    if presence != "present":
        return Amount.unknown()
    parsed = parse_amount_text(value)
    return Amount.known(parsed) if parsed is not None else Amount.unknown()


class PageReading(_Strict):
    page_id: str
    doc_type: DocType
    rotation: Literal[0, 90, 180, 270] = 0
    doc_number: CleanStr = ""
    continues_doc_number: CleanStr = ""
    refers_to_numbers: list[str] = Field(default_factory=list)
    supplier_name: CleanStr = ""
    supplier_eik: CleanStr = ""
    client_name: CleanStr = ""
    client_eik: CleanStr = ""
    issue_date: CleanStr = ""
    service_date: CleanStr = ""
    period_from: CleanStr = ""
    period_to: CleanStr = ""
    description: CleanStr = ""
    currency: CleanStr = ""
    vat_rate: CleanStr = ""
    is_corrected_version: bool = False
    has_handwritten_amendments: bool = False
    has_signature: bool = False
    tax_base: MoneyOnPage
    vat: MoneyOnPage
    gross: MoneyOnPage
    payable: MoneyOnPage
    cover_refs: list[str] = Field(default_factory=list)
    notes: CleanStr = ""
    confidence: Literal["high", "medium", "low"] = "medium"

    @field_validator("supplier_eik", "client_eik", mode="after")
    @classmethod
    def _eik_digits(cls, value: str) -> str:
        # An ЕИК is digits; a "BG" VAT prefix or spaces around it are not part of it.
        digits = "".join(ch for ch in value if ch.isdigit())
        return digits

    @field_validator("refers_to_numbers", "cover_refs", mode="after")
    @classmethod
    def _strip_list(cls, value: list[str]) -> list[str]:
        return [v.strip() for v in value if v and v.strip()]


class ReadingA(_Strict):
    pages: list[PageReading]


class AdjustmentReading(_Strict):
    label: str = ""
    amount: str = ""
    page_id: str = ""
    location: str = ""

    def decimal(self) -> Decimal | None:
        return parse_amount_text(self.amount)


class ReadingB(_Strict):
    currency: str = ""
    vat_rate: str = ""
    work_gross: MoneyWithPage
    discount: MoneyWithPage
    work_amount: MoneyWithPage
    advance_applied: MoneyWithPage
    tax_base: MoneyWithPage
    vat: MoneyWithPage
    invoice_gross: MoneyWithPage
    retention: MoneyWithPage
    explicit_payable: MoneyWithPage
    other_adjustments: list[AdjustmentReading] = Field(default_factory=list)
    retention_already_deducted_in_gross: bool = False
    discount_already_in_work_amount: bool = False
    corrected_versions_counted_once: bool = True
    concerns: list[str] = Field(default_factory=list)


class SignedCoverReading(_Strict):
    is_payment_request_cover: bool
    request_number: str = ""
    project_name: str = ""
    invoice_number: str = ""
    payable: str = ""
    currency: str = ""
    verification_code: str = ""
    has_handwritten_signature: bool = False


class PageCoverageError(ValueError):
    """The answer did not account for every page it was sent, exactly once."""


def check_page_coverage(reading: ReadingA, expected_ids: list[str]) -> None:
    """Every page sent must come back exactly once, and nothing else."""
    seen = [p.page_id for p in reading.pages]
    missing = [pid for pid in expected_ids if pid not in seen]
    extra = [pid for pid in seen if pid not in expected_ids]
    duplicated = sorted({pid for pid in seen if seen.count(pid) > 1})
    if missing or extra or duplicated:
        raise PageCoverageError(f"page coverage: missing={missing} extra={extra} duplicated={duplicated}")
