"""Money rules of a payment request, in Decimal, with unknown kept apart from zero.

Nothing here talks to a model or a database. It takes the amounts a request
holds, works out the totals the cover and the register show, and reports every
place where a printed value and the arithmetic disagree. The totals are always
computed here; a printed total is evidence to compare against, never an input.

Three states, because zero and "could not read it" are different facts and
treating one as the other is how a payable ends up wrong without anyone
noticing:

* ``known``   - a value was read or entered.
* ``absent``  - the documents state there is none (no advance on this act).
  Counts as zero in arithmetic.
* ``unknown`` - nobody could read it. Every total that depends on it is
  unknown too, and an unknown total blocks issuance.

The standard case, which is the only one supported for issuance in the first
version (EUR, 20 % VAT, one invoice per request):

    work after discounts   = work before discounts - discount   (if not printed)
    tax base               = work after discounts - applied advance
    VAT                    = tax base x VAT rate, rounded
    invoice gross          = tax base + VAT
    payable                = invoice gross - retention + other adjustments

A retention is deducted once, here, and only after a person confirmed it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

__all__ = [
    "Adjustment",
    "Amount",
    "Finding",
    "MoneyInputs",
    "RoundingRule",
    "State",
    "Totals",
    "compute_totals",
    "parse_amount_text",
]


class State(StrEnum):
    KNOWN = "known"
    ABSENT = "absent"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Amount:
    """A monetary value together with whether it is known at all."""

    state: State
    value: Decimal | None = None

    @classmethod
    def known(cls, value: Decimal | str | int) -> Amount:
        return cls(State.KNOWN, Decimal(str(value)))

    @classmethod
    def absent(cls) -> Amount:
        return cls(State.ABSENT, None)

    @classmethod
    def unknown(cls) -> Amount:
        return cls(State.UNKNOWN, None)

    @property
    def is_known(self) -> bool:
        return self.state is State.KNOWN

    @property
    def is_unknown(self) -> bool:
        return self.state is State.UNKNOWN

    def arithmetic(self) -> Decimal | None:
        """The value to add up: the value, zero for absent, None for unknown."""
        if self.state is State.KNOWN:
            return self.value
        if self.state is State.ABSENT:
            return Decimal("0")
        return None

    def to_json(self) -> dict[str, Any]:
        return {"state": self.state.value, "value": None if self.value is None else format(self.value, "f")}

    @classmethod
    def from_json(cls, raw: Any) -> Amount:
        """Read the ``{"state", "value"}`` shape back. Anything malformed is unknown."""
        if not isinstance(raw, dict):
            return cls.unknown()
        state = raw.get("state")
        if state == State.ABSENT.value:
            return cls.absent()
        if state == State.KNOWN.value:
            parsed = _to_decimal(raw.get("value"))
            return cls.known(parsed) if parsed is not None else cls.unknown()
        return cls.unknown()


@dataclass(frozen=True)
class Adjustment:
    """A signed amount on top of the payable: a bonus (+) or a penalty (-)."""

    label: str
    amount: Decimal


@dataclass(frozen=True)
class RoundingRule:
    """How a project rounds, and how far a printed value may sit from the arithmetic."""

    places: int = 2
    tolerance: Decimal = Decimal("0.01")

    def q(self, value: Decimal) -> Decimal:
        return value.quantize(Decimal(1).scaleb(-self.places), rounding=ROUND_HALF_UP)

    def agree(self, left: Decimal, right: Decimal) -> bool:
        return abs(self.q(left) - self.q(right)) <= self.tolerance


@dataclass(frozen=True)
class Finding:
    """One thing the arithmetic found. ``blocking`` findings stop issuance."""

    code: str
    field: str
    blocking: bool
    params: dict[str, str] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {"code": self.code, "field": self.field, "blocking": self.blocking, "params": dict(self.params)}


@dataclass
class MoneyInputs:
    """What a request holds before totals are computed.

    ``printed_*`` are the totals as printed on the documents. They are compared
    against the computed totals and never feed them.
    """

    work_gross: Amount = field(default_factory=Amount.unknown)
    discount: Amount = field(default_factory=Amount.absent)
    work_amount: Amount = field(default_factory=Amount.unknown)
    advance_applied: Amount = field(default_factory=Amount.absent)
    retention: Amount = field(default_factory=Amount.absent)
    adjustments: list[Adjustment] = field(default_factory=list)
    vat_rate: Decimal | None = Decimal("20")
    printed_tax_base: Amount = field(default_factory=Amount.unknown)
    printed_vat: Amount = field(default_factory=Amount.unknown)
    printed_gross: Amount = field(default_factory=Amount.unknown)
    printed_payable: Amount = field(default_factory=Amount.unknown)


@dataclass
class Totals:
    """Computed totals and what the comparison found."""

    work_amount: Amount
    tax_base: Amount
    vat_amount: Amount
    invoice_gross: Amount
    adjustments_total: Decimal
    payable: Amount
    findings: list[Finding]

    @property
    def blocking(self) -> list[Finding]:
        return [f for f in self.findings if f.blocking]

    def to_json(self) -> dict[str, Any]:
        return {
            "work_amount": self.work_amount.to_json(),
            "tax_base": self.tax_base.to_json(),
            "vat_amount": self.vat_amount.to_json(),
            "invoice_gross": self.invoice_gross.to_json(),
            "adjustments_total": format(self.adjustments_total, "f"),
            "payable": self.payable.to_json(),
        }


def _to_decimal(raw: Any) -> Decimal | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, Decimal):
        return raw
    if isinstance(raw, int):
        return Decimal(raw)
    if isinstance(raw, float):
        # Never trust a binary float with money; go through its shortest repr.
        return Decimal(repr(raw))
    if isinstance(raw, str):
        return parse_amount_text(raw)
    return None


_CURRENCY_TOKENS = re.compile(r"(?i)(eur|euro|евро|bgn|лв\.?|лева|€|\$)")
_SPACES = re.compile(r"[\s\u00a0\u2009\u202f']")


def parse_amount_text(text: str) -> Decimal | None:
    """Read an amount as written on a Bulgarian or international document.

    Accepts ``1 234,56``, ``1.234,56``, ``1,234.56``, ``1234.56``, ``-12,5``,
    ``(12.50)`` and a trailing minus, with or without a currency mark. A single
    separator followed by exactly three digits is a thousands separator
    (``1.234`` is one thousand two hundred and thirty-four), because money is
    never written with three decimals. Returns None for anything that is not a
    number, so a misread never turns into a zero.
    """
    if text is None:
        return None
    s = _CURRENCY_TOKENS.sub("", str(text))
    s = _SPACES.sub("", s).strip()
    if not s:
        return None
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative, s = True, s[1:-1]
    if s.endswith("-"):
        negative, s = True, s[:-1]
    if s.startswith("-") or s.startswith("−"):
        negative, s = True, s[1:]
    elif s.startswith("+"):
        s = s[1:]
    if not s or not re.fullmatch(r"[0-9.,]+", s):
        return None

    last_dot, last_comma = s.rfind("."), s.rfind(",")
    if last_dot >= 0 and last_comma >= 0:
        decimal_sep = "." if last_dot > last_comma else ","
        thousands_sep = "," if decimal_sep == "." else "."
        s = s.replace(thousands_sep, "")
        if s.count(decimal_sep) > 1:
            return None
        s = s.replace(decimal_sep, ".")
    elif last_dot >= 0 or last_comma >= 0:
        sep = "." if last_dot >= 0 else ","
        parts = s.split(sep)
        if len(parts) > 2:
            # Several of the same separator can only be thousands groups.
            if not all(len(p) == 3 for p in parts[1:]):
                return None
            s = "".join(parts)
        elif len(parts[1]) == 3:
            s = "".join(parts)
        elif 1 <= len(parts[1]) <= 2:
            s = parts[0] + "." + parts[1]
        else:
            return None
    try:
        value = Decimal(s)
    except InvalidOperation:
        return None
    return -value if negative else value


def compute_totals(inputs: MoneyInputs, rule: RoundingRule | None = None) -> Totals:
    """Work out the totals of a request and compare them with the printed ones."""
    rule = rule or RoundingRule()
    findings: list[Finding] = []

    # 1. Work after discounts. A printed figure wins; it is checked against
    #    gross minus discount when both of those are known too, which is how a
    #    discount that was already taken shows up instead of being taken twice.
    work = inputs.work_amount
    gross_work, discount = inputs.work_gross, inputs.discount
    if work.is_known:
        if gross_work.is_known and not discount.is_unknown:
            expected = gross_work.value - (discount.arithmetic() or Decimal("0"))  # type: ignore[operator]
            if not rule.agree(expected, work.value):  # type: ignore[arg-type]
                findings.append(
                    Finding(
                        "discount_inconsistent",
                        "work_amount",
                        True,
                        {"expected": _fmt(rule.q(expected)), "found": _fmt(rule.q(work.value))},  # type: ignore[arg-type]
                    )
                )
    elif gross_work.is_known and not discount.is_unknown:
        work = Amount.known(gross_work.value - (discount.arithmetic() or Decimal("0")))  # type: ignore[operator]
    else:
        work = Amount.unknown()
    if work.is_unknown:
        findings.append(Finding("unknown_value", "work_amount", True))
    if inputs.discount.is_unknown:
        findings.append(Finding("unknown_value", "discount", True))

    # 2. Tax base = work after discounts less the applied advance.
    advance = inputs.advance_applied.arithmetic()
    if inputs.advance_applied.is_unknown:
        findings.append(Finding("unknown_value", "advance_applied", True))
    tax_base = _sub(work, advance)
    if work.is_known and advance is not None and advance > work.value:  # type: ignore[operator]
        findings.append(
            Finding(
                "advance_exceeds_work", "advance_applied", True, {"advance": _fmt(advance), "work": _fmt(work.value)}
            )
        )

    # 3. VAT and gross.
    if inputs.vat_rate is None:
        findings.append(Finding("unknown_value", "vat_rate", True))
        vat = Amount.unknown()
    elif tax_base.is_known:
        vat = Amount.known(rule.q(tax_base.value * inputs.vat_rate / Decimal(100)))  # type: ignore[operator]
    else:
        vat = Amount.unknown()
    if inputs.vat_rate is not None and inputs.vat_rate != Decimal("20"):
        findings.append(Finding("vat_rate_nonstandard", "vat_rate", True, {"rate": _fmt(inputs.vat_rate)}))
    gross = _add(tax_base, vat.arithmetic()) if not vat.is_unknown else Amount.unknown()

    # 4. Payable. Retention once, adjustments signed.
    adjustments_total = sum((a.amount for a in inputs.adjustments), Decimal("0"))
    retention = inputs.retention.arithmetic()
    if inputs.retention.is_unknown:
        findings.append(Finding("unknown_value", "retention", True))
    payable = _sub(gross, retention)
    if payable.is_known:
        payable = Amount.known(payable.value + adjustments_total)  # type: ignore[operator]
    if payable.is_known and payable.value < 0:  # type: ignore[operator]
        findings.append(Finding("negative_payable", "payable", True, {"payable": _fmt(rule.q(payable.value))}))  # type: ignore[arg-type]

    # 5. Printed totals against the arithmetic.
    for printed, computed, name in (
        (inputs.printed_tax_base, tax_base, "tax_base"),
        (inputs.printed_vat, vat, "vat_amount"),
        (inputs.printed_gross, gross, "invoice_gross"),
        (inputs.printed_payable, payable, "payable"),
    ):
        if printed.is_known and computed.is_known and not rule.agree(printed.value, computed.value):  # type: ignore[arg-type]
            findings.append(
                Finding(
                    "printed_mismatch",
                    name,
                    True,
                    {"printed": _fmt(rule.q(printed.value)), "computed": _fmt(rule.q(computed.value))},  # type: ignore[arg-type]
                )
            )

    # A printed invoice gross that already equals gross minus the retention
    # means the retention was deducted on the invoice itself. Deducting it
    # again here would take it twice.
    if (
        inputs.printed_gross.is_known
        and gross.is_known
        and retention is not None
        and retention > 0
        and rule.agree(inputs.printed_gross.value, gross.value - retention)  # type: ignore[operator, arg-type]
        and not rule.agree(inputs.printed_gross.value, gross.value)  # type: ignore[arg-type]
    ):
        findings.append(Finding("retention_already_deducted", "retention", True, {"retention": _fmt(retention)}))

    return Totals(
        work_amount=_q_amount(work, rule),
        tax_base=_q_amount(tax_base, rule),
        vat_amount=_q_amount(vat, rule),
        invoice_gross=_q_amount(gross, rule),
        adjustments_total=rule.q(adjustments_total),
        payable=_q_amount(payable, rule),
        findings=findings,
    )


def _sub(left: Amount, right: Decimal | None) -> Amount:
    if not left.is_known or right is None:
        return Amount.unknown()
    return Amount.known(left.value - right)  # type: ignore[operator]


def _add(left: Amount, right: Decimal | None) -> Amount:
    if not left.is_known or right is None:
        return Amount.unknown()
    return Amount.known(left.value + right)  # type: ignore[operator]


def _q_amount(amount: Amount, rule: RoundingRule) -> Amount:
    if amount.is_known:
        return Amount.known(rule.q(amount.value))  # type: ignore[arg-type]
    return amount


def _fmt(value: Decimal) -> str:
    return format(value, "f")
