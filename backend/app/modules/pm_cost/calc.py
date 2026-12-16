"""Pure calculation engine for PM Control budgets, commitments, rates, and cash flow (T05).

Implements ``docs/pm-control/budget-rules.md`` sections 6.1-6.3 as pure functions
over immutable input dataclasses with zero database, HTTP, or I/O dependencies:

- Section 6.1: Payment net/VAT derivation from gross bank payments, fixed
  BGN->EUR currency conversion via ``app.core.euro_conversion``, ``Decimal``
  arithmetic, half-up 2-decimal rounding for payment storage and display only,
  and status filtering (only ``confirmed`` records count).
- Section 6.2: Per-commitment calculations across ``acts`` and ``invoices``
  certification modes, superseded awards, variations (approved & forecast-included
  pending), opening positions, direct commitments, retention, and review flags.
- Section 6.3: Single-point commitment-to-activity distribution for unpaid,
  advance outstanding, and retention (open decision D1 default), activity tree
  roll-ups with child overrun drawers, unallocated payments row, draft vs
  approved budget-line and RZP evaluation, contingency, actual rates (activity
  and per-line), monthly cash flow (actual + planned), and portfolio totals.
- Full traceability: every calculated figure carries the deduplicated UUIDs of
  the underlying records so the UI (T06a/T06b) can open them directly.

Hard rules enforced here:
- R2: Zero imports from or side effects on ``finance``.
- R14: Balances (unpaid, advance outstanding, retention) are computed per
  commitment first and never netted across contractors or commitments.
- Module boundaries (CORE.md section 5): never imports ``pm_archive`` or
  ``pm_intake``.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from app.core.euro_conversion import EURO, fixed_rate_between, is_replaced_by_euro, to_euro

_ZERO = Decimal("0")
_ONE = Decimal("1")
_CENT = Decimal("0.01")
_HUNDRED = Decimal("100")
# Fixed high internal scale (10^-12) for intermediate proportional divisions.
# Keeps 10 orders of magnitude below display cents while leaving 16 integer
# digits in Python's 28-digit Decimal context so additions/subtractions across
# commitments, activity trees, and monthly buckets conserve sums identically.
_INTERNAL_SCALE = Decimal("0.000000000001")

#: Deterministic namespace for implicit direct-commitment synthetic IDs.
_DIRECT_COMMITMENT_NAMESPACE = uuid.UUID("6d8a2f4b-1b7c-4f21-9b92-4e7e2c11a803")

RateStatusLabel = Literal["final", "forecast"]
ReviewFlagCode = Literal[
    "invoice_without_act",
    "act_on_invoices_mode",
    "commitment_overpaid",
    "payment_needs_vat_review",
    "payment_missing_net",
]


# ── Section 6.1: Rounding, currency conversion & payment net/VAT derivation ─


def round_money(value: Decimal) -> Decimal:
    """Round a ``Decimal`` amount half-up to 2 decimal places (display/export/payment storage)."""
    return Decimal(str(value)).quantize(_CENT, rounding=ROUND_HALF_UP)


def convert_amount(amount: Decimal, from_currency: str | None, to_currency: str | None = EURO) -> Decimal:
    """Convert ``amount`` from ``from_currency`` to ``to_currency`` using legal fixed rates.

    Delegates BGN->EUR conversion directly to ``app.core.euro_conversion.to_euro``
    (fixed rate 1.95583 per budget-rules.md 6.1). Same-currency amounts pass
    through without rounding so intermediate arithmetic keeps full precision.
    """
    value = amount if isinstance(amount, Decimal) else Decimal(str(amount))
    src = (from_currency or EURO).strip().upper()
    dst = (to_currency or EURO).strip().upper()
    if src == dst:
        return value
    if dst == EURO and is_replaced_by_euro(src):
        return to_euro(value, src)
    rate = fixed_rate_between(src, dst)
    if rate is None:
        raise ValueError(f"Unsupported fixed currency conversion: {src} -> {dst}")
    return value * rate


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

    Single source of truth for budget-rules.md section 6.1, called by every
    payment confirmation path:
    - Never assumes a VAT rate.
    - ``net`` is rounded half-up to 2 decimal places when stored.
    - ``vat = gross - net`` so ``net + vat == gross`` always holds.
    - Raises :class:`PaymentDerivationError` whenever net cannot be derived.
    """
    gross_q = round_money(gross)

    if vat_treatment in ("no_vat", "reverse_charge"):
        return gross_q, Decimal("0.00"), vat_treatment

    if vat_treatment == "typed_rate":
        if typed_vat_rate is None:
            raise PaymentDerivationError("typed_vat_rate is required when vat_treatment is 'typed_rate'")
        rate_dec = Decimal(str(typed_vat_rate))
        if rate_dec < _ZERO:
            raise PaymentDerivationError("typed_vat_rate must be non-negative")
        divisor = _ONE + (rate_dec / _HUNDRED)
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
            _ZERO,
        ).quantize(_CENT, rounding=ROUND_HALF_UP)
        if total_settled != gross_q:
            raise PaymentDerivationError(
                f"Invoice settlement total ({total_settled}) must equal payment gross ({gross_q})"
            )

        net_unrounded = _ZERO
        for share in invoice_settlements:
            settled = Decimal(str(share.settled_gross))
            inv_net = Decimal(str(share.invoice_net))
            inv_vat = Decimal(str(share.invoice_vat))
            inv_gross = inv_net + inv_vat
            if inv_gross == _ZERO:
                raise PaymentDerivationError("Cannot derive payment net from a zero-gross invoice")
            net_unrounded += settled * inv_net / inv_gross

        net = net_unrounded.quantize(_CENT, rounding=ROUND_HALF_UP)
        vat = gross_q - net
        return net, vat, "from_settlements"

    raise PaymentDerivationError(f"Unsupported VAT treatment: {vat_treatment!r}")


# ── Pure input dataclasses ──────────────────────────────────────────────────


@dataclass(frozen=True)
class ActivityInput:
    """Firm-wide activity catalogue node (both active and inactive)."""

    id: uuid.UUID
    code: str
    name: str
    parent_id: uuid.UUID | None = None
    sort_order: int = 0
    is_active: bool = True
    replaced_by: tuple[str, ...] = ()


@dataclass(frozen=True)
class AreaKindInput:
    """Firm-wide measurement area kind."""

    id: uuid.UUID
    code: str
    name: str
    name_en: str | None = None
    is_default_rzp: bool = False
    is_active: bool = True


@dataclass(frozen=True)
class ProjectAreaInput:
    """One measured area entry belonging to a project."""

    id: uuid.UUID
    area_kind_id: uuid.UUID
    area_m2: Decimal
    label: str = ""


@dataclass(frozen=True)
class BudgetVersionInput:
    """Budget version header (draft or approved)."""

    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    kind: str = "preliminary"
    status: str = "draft"
    rzp_area_at_approval: Decimal | None = None


@dataclass(frozen=True)
class BudgetLineInput:
    """One line of a budget version."""

    id: uuid.UUID
    version_id: uuid.UUID
    activity_id: uuid.UUID
    label: str = ""
    sort_order: int = 0
    basis_type: str = "area_kinds"
    basis_area_kind_ids: tuple[uuid.UUID, ...] = ()
    basis_quantity: Decimal | None = None
    basis_unit: str | None = None
    basis_quantity_at_approval: Decimal | None = None
    rate: Decimal | None = None
    typed_amount: Decimal | None = None
    rate_source_type: str | None = None
    rate_source_id: uuid.UUID | None = None
    rate_source_label: str | None = None
    source_rate: Decimal | None = None
    note: str = ""


@dataclass(frozen=True)
class ContingencyInput:
    """Contingency percentage attached to a budget version."""

    version_id: uuid.UUID
    percentage: Decimal


@dataclass(frozen=True)
class CommitmentInput:
    """Contract, award, or direct-cost commitment."""

    id: uuid.UUID
    kind: str = "contract"
    certification_mode: str = "acts"
    number: str = ""
    commitment_date: date | None = None
    contragent_id: uuid.UUID | None = None
    value: Decimal = _ZERO
    currency: str = EURO
    supersedes_id: uuid.UUID | None = None
    status: str = "confirmed"
    payment_term_days: int = 30
    description: str = ""


@dataclass(frozen=True)
class VariationInput:
    """Variation order on a commitment."""

    id: uuid.UUID
    commitment_id: uuid.UUID
    amount: Decimal
    number: str = ""
    status: str = "pending"
    include_in_forecast: bool = False


@dataclass(frozen=True)
class ActInput:
    """Act 19 cumulative certification protocol on a commitment."""

    id: uuid.UUID
    commitment_id: uuid.UUID
    act_date: date
    cumulative_value: Decimal
    number: str = ""
    retention: Decimal = _ZERO
    advance_recovery: Decimal = _ZERO
    is_opening: bool = False
    status: str = "confirmed"
    created_at: datetime | None = None


@dataclass(frozen=True)
class InvoiceInput:
    """Commercial invoice or credit note."""

    id: uuid.UUID
    invoice_date: date
    net: Decimal
    vat: Decimal = _ZERO
    commitment_id: uuid.UUID | None = None
    act_id: uuid.UUID | None = None
    number: str = ""
    currency: str = EURO
    is_credit_note: bool = False
    is_opening: bool = False
    status: str = "confirmed"


@dataclass(frozen=True)
class PaymentInput:
    """Gross bank payment with derived net and VAT when confirmed."""

    id: uuid.UUID
    payment_date: date
    gross: Decimal
    net: Decimal | None = None
    vat: Decimal | None = None
    commitment_id: uuid.UUID | None = None
    contragent_id: uuid.UUID | None = None
    vat_treatment: str | None = None
    typed_vat_rate: Decimal | None = None
    currency: str = EURO
    is_advance: bool = False
    is_opening: bool = False
    status: str = "confirmed"


@dataclass(frozen=True)
class SettlementInput:
    """Link between a payment share and an act or invoice."""

    id: uuid.UUID
    payment_id: uuid.UUID
    amount: Decimal
    act_id: uuid.UUID | None = None
    invoice_id: uuid.UUID | None = None


@dataclass(frozen=True)
class AllocationInput:
    """Activity (and optional budget line) allocation for a commitment, act, invoice or payment."""

    id: uuid.UUID
    activity_id: uuid.UUID
    commitment_id: uuid.UUID | None = None
    act_id: uuid.UUID | None = None
    invoice_id: uuid.UUID | None = None
    payment_id: uuid.UUID | None = None
    budget_line_id: uuid.UUID | None = None
    amount: Decimal | None = None
    percentage: Decimal | None = None


@dataclass(frozen=True)
class EstimateInput:
    """Typed cost estimate for uncontracted work on an activity."""

    id: uuid.UUID
    activity_id: uuid.UUID
    amount: Decimal
    currency: str = EURO
    note: str = ""
    status: str = "confirmed"


@dataclass(frozen=True)
class ProjectCalcInput:
    """Complete immutable snapshot of a project's inputs for pure calculation."""

    project_id: uuid.UUID
    project_currency: str = EURO
    rzp_area_kind_id: uuid.UUID | None = None
    start_date: date | None = None
    end_date: date | None = None
    is_complete: bool = False
    activities: tuple[ActivityInput, ...] = ()
    area_kinds: tuple[AreaKindInput, ...] = ()
    project_areas: tuple[ProjectAreaInput, ...] = ()
    budget_version: BudgetVersionInput | None = None
    budget_lines: tuple[BudgetLineInput, ...] = ()
    contingency: ContingencyInput | None = None
    commitments: tuple[CommitmentInput, ...] = ()
    variations: tuple[VariationInput, ...] = ()
    acts: tuple[ActInput, ...] = ()
    invoices: tuple[InvoiceInput, ...] = ()
    payments: tuple[PaymentInput, ...] = ()
    settlements: tuple[SettlementInput, ...] = ()
    allocations: tuple[AllocationInput, ...] = ()
    estimates: tuple[EstimateInput, ...] = ()
    planned_months: tuple[str, ...] | None = None
    as_of_date: date | None = None


# ── Output dataclasses & traceability ───────────────────────────────────────


def _dedupe_uuids(items: Iterable[uuid.UUID]) -> tuple[uuid.UUID, ...]:
    """Deduplicate UUIDs while preserving insertion order."""
    return tuple(dict.fromkeys(items))


@dataclass(frozen=True)
class RecordIds:
    """IDs of every source record behind a calculated figure (T05 step 4)."""

    budget_line_ids: tuple[uuid.UUID, ...] = ()
    commitment_ids: tuple[uuid.UUID, ...] = ()
    variation_ids: tuple[uuid.UUID, ...] = ()
    act_ids: tuple[uuid.UUID, ...] = ()
    invoice_ids: tuple[uuid.UUID, ...] = ()
    payment_ids: tuple[uuid.UUID, ...] = ()
    estimate_ids: tuple[uuid.UUID, ...] = ()
    area_ids: tuple[uuid.UUID, ...] = ()

    def merge(self, other: RecordIds) -> RecordIds:
        """Return a new :class:`RecordIds` combining ``self`` and ``other``."""
        return RecordIds(
            budget_line_ids=_dedupe_uuids((*self.budget_line_ids, *other.budget_line_ids)),
            commitment_ids=_dedupe_uuids((*self.commitment_ids, *other.commitment_ids)),
            variation_ids=_dedupe_uuids((*self.variation_ids, *other.variation_ids)),
            act_ids=_dedupe_uuids((*self.act_ids, *other.act_ids)),
            invoice_ids=_dedupe_uuids((*self.invoice_ids, *other.invoice_ids)),
            payment_ids=_dedupe_uuids((*self.payment_ids, *other.payment_ids)),
            estimate_ids=_dedupe_uuids((*self.estimate_ids, *other.estimate_ids)),
            area_ids=_dedupe_uuids((*self.area_ids, *other.area_ids)),
        )


def merge_record_ids(items: Iterable[RecordIds]) -> RecordIds:
    """Merge an iterable of :class:`RecordIds` efficiently in one pass."""
    budget_lines: dict[uuid.UUID, None] = {}
    commitments: dict[uuid.UUID, None] = {}
    variations: dict[uuid.UUID, None] = {}
    acts: dict[uuid.UUID, None] = {}
    invoices: dict[uuid.UUID, None] = {}
    payments: dict[uuid.UUID, None] = {}
    estimates: dict[uuid.UUID, None] = {}
    areas: dict[uuid.UUID, None] = {}
    for rec in items:
        for uid in rec.budget_line_ids:
            budget_lines[uid] = None
        for uid in rec.commitment_ids:
            commitments[uid] = None
        for uid in rec.variation_ids:
            variations[uid] = None
        for uid in rec.act_ids:
            acts[uid] = None
        for uid in rec.invoice_ids:
            invoices[uid] = None
        for uid in rec.payment_ids:
            payments[uid] = None
        for uid in rec.estimate_ids:
            estimates[uid] = None
        for uid in rec.area_ids:
            areas[uid] = None
    return RecordIds(
        budget_line_ids=tuple(budget_lines),
        commitment_ids=tuple(commitments),
        variation_ids=tuple(variations),
        act_ids=tuple(acts),
        invoice_ids=tuple(invoices),
        payment_ids=tuple(payments),
        estimate_ids=tuple(estimates),
        area_ids=tuple(areas),
    )


@dataclass(frozen=True)
class ReviewFlag:
    """A commercial anomaly surfaced by the calculation engine for operator review."""

    code: ReviewFlagCode
    message: str
    commitment_id: uuid.UUID | None = None
    record_id: uuid.UUID | None = None
    record_kind: str = ""


@dataclass(frozen=True)
class ActivityBalanceShare:
    """One activity's share of a commitment's unpaid, advance outstanding, and retention."""

    activity_id: uuid.UUID
    unpaid: Decimal
    advance_outstanding: Decimal
    retention: Decimal


@dataclass(frozen=True)
class CommitmentActivityBreakdown:
    """One activity's slice of a single commitment's calculated figures."""

    activity_id: uuid.UUID
    committed: Decimal
    certified: Decimal
    invoiced: Decimal
    paid: Decimal
    unpaid: Decimal
    advance_outstanding: Decimal
    retention: Decimal
    forecast: Decimal
    remaining_work: Decimal
    cash_still_to_pay: Decimal
    record_ids: RecordIds = field(default_factory=RecordIds)


@dataclass(frozen=True)
class CommitmentResult:
    """Calculated totals for a single commitment (contract, award, or direct)."""

    commitment_id: uuid.UUID
    kind: str
    certification_mode: str
    number: str
    contragent_id: uuid.UUID | None
    is_implicit_direct: bool
    payment_term_days: int
    base_value: Decimal
    approved_variations: Decimal
    value: Decimal
    pending_in_forecast: Decimal
    certified: Decimal
    invoiced: Decimal
    paid: Decimal
    retention: Decimal
    unpaid: Decimal
    advance_outstanding: Decimal
    forecast: Decimal
    remaining_work: Decimal
    cash_still_to_pay: Decimal
    is_overpaid: bool
    latest_act_id: uuid.UUID | None
    by_activity: dict[uuid.UUID, CommitmentActivityBreakdown]
    review_flags: tuple[ReviewFlag, ...]
    record_ids: RecordIds


@dataclass(frozen=True)
class BudgetLineResult:
    """Evaluated budget line with resolved basis quantity, amount, per-m2 RZP, and provenance."""

    line_id: uuid.UUID
    version_id: uuid.UUID
    activity_id: uuid.UUID
    label: str
    sort_order: int
    basis_type: str
    basis_area_kind_ids: tuple[uuid.UUID, ...]
    basis_unit: str | None
    effective_basis_quantity: Decimal
    rate: Decimal | None
    typed_amount: Decimal | None
    effective_rate: Decimal | None
    amount: Decimal
    per_m2_rzp: Decimal | None
    source_rate: Decimal | None
    rate_source_type: str | None
    rate_source_id: uuid.UUID | None
    rate_source_label: str | None
    note: str
    is_rate_overridden: bool
    record_ids: RecordIds


@dataclass(frozen=True)
class BudgetSummaryResult:
    """Evaluated budget version including lines, contingency, and effective RZP area."""

    version_id: uuid.UUID | None
    status: str | None
    effective_rzp_area: Decimal | None
    lines: tuple[BudgetLineResult, ...]
    base_lines_total: Decimal
    contingency_pct: Decimal
    contingency_amount: Decimal
    budget_total: Decimal
    budget_per_m2_rzp: Decimal | None
    record_ids: RecordIds


@dataclass(frozen=True)
class OverrunItem:
    """Child activity overrun surfaced in a parent activity's detail drawer (Case 11)."""

    activity_id: uuid.UUID
    activity_code: str
    activity_name: str
    overrun: Decimal


@dataclass(frozen=True)
class ActivityResult:
    """Calculated figures for one activity node (leaf or rolled-up parent)."""

    activity_id: uuid.UUID
    code: str
    name: str
    parent_id: uuid.UUID | None
    sort_order: int
    is_active: bool
    replaced_by: tuple[str, ...]
    is_leaf: bool
    budget: Decimal
    budget_per_m2_rzp: Decimal | None
    single_unit_rate: Decimal | None
    shared_basis_quantity: Decimal | None
    shared_basis_unit: str | None
    committed: Decimal
    certified: Decimal
    invoiced: Decimal
    paid: Decimal
    unpaid: Decimal
    advance_outstanding: Decimal
    retention: Decimal
    estimate: Decimal
    forecast: Decimal
    forecast_per_m2_rzp: Decimal | None
    remaining_work: Decimal
    cash_still_to_pay: Decimal
    variance: Decimal
    saving: Decimal
    overrun: Decimal
    procurement_saving: Decimal | None
    drawer_overruns: tuple[OverrunItem, ...]
    budget_lines: tuple[BudgetLineResult, ...]
    record_ids: RecordIds


@dataclass(frozen=True)
class UnallocatedRowResult:
    """Payments with neither a commitment nor an activity (Case 10)."""

    paid: Decimal
    record_ids: RecordIds
    label_bg: str = "Неразпределени"
    label_en: str = "Unallocated"


@dataclass(frozen=True)
class BudgetLineActualRate:
    """Actual/forecast unit rate for one budget line (when every activity allocation names a line)."""

    budget_line_id: uuid.UUID
    activity_id: uuid.UUID
    label: str
    basis_quantity: Decimal
    basis_unit: str | None
    forecast_amount: Decimal
    rate_per_unit: Decimal | None
    rate_per_m2_rzp: Decimal | None
    status_label: RateStatusLabel
    record_ids: RecordIds


@dataclass(frozen=True)
class ActivityActualRate:
    """Actual/forecast rate for an activity, for reuse and cross-project comparison (6.3)."""

    activity_id: uuid.UUID
    code: str
    name: str
    forecast_amount: Decimal
    basis_quantity: Decimal | None
    basis_unit: str | None
    rate_per_unit: Decimal | None
    rate_per_m2_rzp: Decimal | None
    status_label: RateStatusLabel
    per_line_rates: tuple[BudgetLineActualRate, ...]
    record_ids: RecordIds


@dataclass(frozen=True)
class MonthlyCashFlowBucket:
    """Actual and planned cash flow for one calendar month (``YYYY-MM``)."""

    month: str
    actual: Decimal
    planned: Decimal
    planned_due_unpaid: Decimal
    planned_spread: Decimal
    actual_payment_ids: tuple[uuid.UUID, ...]
    planned_record_ids: RecordIds


@dataclass(frozen=True)
class CashFlowResult:
    """Project-level monthly cash flow schedule (6.3)."""

    months: tuple[MonthlyCashFlowBucket, ...]
    total_actual: Decimal
    total_planned: Decimal
    unscheduled_planned: Decimal


@dataclass(frozen=True)
class ProjectTotalsResult:
    """Grand totals for the project across all activities, contingency, and unallocated payments."""

    budget_base_lines: Decimal
    contingency_amount: Decimal
    budget_total: Decimal
    budget_per_m2_rzp: Decimal | None
    committed: Decimal
    certified: Decimal
    invoiced: Decimal
    paid: Decimal
    activity_paid: Decimal
    unallocated_paid: Decimal
    unpaid: Decimal
    advance_outstanding: Decimal
    retention: Decimal
    estimate: Decimal
    forecast: Decimal
    forecast_per_m2_rzp: Decimal | None
    remaining_work: Decimal
    cash_still_to_pay: Decimal
    variance: Decimal
    saving: Decimal
    overrun: Decimal
    record_ids: RecordIds


@dataclass(frozen=True)
class ProjectCalculationResult:
    """Complete calculation output for one project."""

    project_id: uuid.UUID
    currency: str
    effective_rzp_area: Decimal | None
    rate_status_label: RateStatusLabel
    budget: BudgetSummaryResult
    commitments: tuple[CommitmentResult, ...]
    superseded_commitment_ids: tuple[uuid.UUID, ...]
    activities: dict[uuid.UUID, ActivityResult]
    activities_ordered: tuple[ActivityResult, ...]
    root_activity_ids: tuple[uuid.UUID, ...]
    unallocated: UnallocatedRowResult
    totals: ProjectTotalsResult
    actual_rates: dict[uuid.UUID, ActivityActualRate]
    cash_flow: CashFlowResult
    review_flags: tuple[ReviewFlag, ...]


@dataclass(frozen=True)
class PortfolioCalculationResult:
    """Aggregated totals and monthly cash flow across multiple accessible projects (6.3)."""

    project_ids: tuple[uuid.UUID, ...]
    currency: str
    budget_total: Decimal
    committed: Decimal
    certified: Decimal
    invoiced: Decimal
    paid: Decimal
    unpaid: Decimal
    advance_outstanding: Decimal
    retention: Decimal
    forecast: Decimal
    remaining_work: Decimal
    cash_still_to_pay: Decimal
    variance: Decimal
    cash_flow: CashFlowResult


# ── Pure distribution & allocation helpers ──────────────────────────────────


def _split_by_weights(
    total: Decimal,
    weights: Mapping[uuid.UUID, Decimal],
) -> dict[uuid.UUID, Decimal]:
    """Distribute ``total`` proportionally across positive weights with exact sum conservation.

    Zero-weight keys always receive ``Decimal("0")``. Any sub-ulp division
    residual (e.g. 1/3 splits) is absorbed by the last positive-weight key so
    ``sum(result.values()) == total`` holds identically in ``Decimal``.
    """
    if not weights:
        return {}
    result: dict[uuid.UUID, Decimal] = dict.fromkeys(weights, _ZERO)
    positive_items = [(k, w) for k, w in weights.items() if w > _ZERO]
    if total == _ZERO or not positive_items:
        return result

    weight_sum = sum((w for _, w in positive_items), _ZERO)
    if weight_sum <= _ZERO:
        return result

    allocated = _ZERO
    last_idx = len(positive_items) - 1
    for idx, (key, weight) in enumerate(positive_items):
        if idx == last_idx:
            result[key] = total - allocated
        else:
            share = (total * weight / weight_sum).quantize(_INTERNAL_SCALE, rounding=ROUND_HALF_UP)
            result[key] = share
            allocated += share
    return result


def _weights_from_allocations(allocations: Sequence[AllocationInput]) -> dict[uuid.UUID, Decimal]:
    """Collapse allocation rows into positive weights keyed by ``activity_id``."""
    weights: dict[uuid.UUID, Decimal] = {}
    for alloc in allocations:
        raw = alloc.percentage if alloc.percentage is not None else alloc.amount
        if raw is None:
            continue
        w = abs(raw)
        if alloc.activity_id not in weights:
            weights[alloc.activity_id] = w
        else:
            weights[alloc.activity_id] += w
    return weights


def _split_amount_by_allocations(
    total: Decimal,
    allocations: Sequence[AllocationInput],
    fallback_weights: Mapping[uuid.UUID, Decimal] | None = None,
) -> dict[uuid.UUID, Decimal]:
    """Split ``total`` across activities using ``allocations`` or ``fallback_weights``."""
    weights = _weights_from_allocations(allocations)
    if not weights and fallback_weights:
        weights = dict(fallback_weights)
    if not weights:
        return {}
    return _split_by_weights(total, weights)


def distribute_commitment_balances_to_activities(
    *,
    unpaid: Decimal,
    advance_outstanding: Decimal,
    retention: Decimal,
    certified_by_activity: Mapping[uuid.UUID, Decimal],
    paid_by_activity: Mapping[uuid.UUID, Decimal],
    commitment_weights: Mapping[uuid.UUID, Decimal] | None = None,
) -> dict[uuid.UUID, ActivityBalanceShare]:
    """Distribute commitment-level unpaid, advance outstanding, and retention to activities.

    Single-function implementation of budget-rules.md section 6.3 / open decision D1:
    - ``unpaid`` and ``retention`` are distributed in proportion to each activity's
      share of the commitment's certified amount.
    - ``advance_outstanding`` is distributed in proportion to each activity's
      share of the commitment's paid amount.

    Fallback when a denominator is zero (e.g. retention or unpaid present without
    positive per-activity certified amounts, or advance without positive paid):
    uses ``commitment_weights`` so activity shares still sum identically to the
    commitment's balances whenever activities are present.
    """
    activity_ids = _dedupe_uuids(
        (
            *(commitment_weights.keys() if commitment_weights else ()),
            *certified_by_activity.keys(),
            *paid_by_activity.keys(),
        )
    )
    if not activity_ids:
        return {}

    cert_weights = {aid: max(certified_by_activity.get(aid, _ZERO), _ZERO) for aid in activity_ids}
    if sum(cert_weights.values(), _ZERO) <= _ZERO and commitment_weights:
        cert_weights = {aid: max(commitment_weights.get(aid, _ZERO), _ZERO) for aid in activity_ids}

    paid_weights = {aid: max(paid_by_activity.get(aid, _ZERO), _ZERO) for aid in activity_ids}
    if sum(paid_weights.values(), _ZERO) <= _ZERO and commitment_weights:
        paid_weights = {aid: max(commitment_weights.get(aid, _ZERO), _ZERO) for aid in activity_ids}

    unpaid_shares = _split_by_weights(unpaid, cert_weights)
    retention_shares = _split_by_weights(retention, cert_weights)
    advance_shares = _split_by_weights(advance_outstanding, paid_weights)

    return {
        aid: ActivityBalanceShare(
            activity_id=aid,
            unpaid=unpaid_shares.get(aid, _ZERO),
            advance_outstanding=advance_shares.get(aid, _ZERO),
            retention=retention_shares.get(aid, _ZERO),
        )
        for aid in activity_ids
    }


def _distribute_cash_still_to_pay(
    cash_still_to_pay: Decimal,
    forecast_by_activity: Mapping[uuid.UUID, Decimal],
    paid_by_activity: Mapping[uuid.UUID, Decimal],
    fallback_weights: Mapping[uuid.UUID, Decimal],
) -> dict[uuid.UUID, Decimal]:
    """Split a commitment's ``cash_still_to_pay = max(F - P, 0)`` across its activities.

    When every activity has ``F_a >= P_a``, each activity receives ``F_a - P_a``
    exactly. When one activity is internally ahead of its share while the
    commitment overall still owes cash, shares are distributed proportionally to
    ``max(F_a - P_a, 0)`` so every share is non-negative and sums exactly to
    ``cash_still_to_pay``.
    """
    activity_ids = _dedupe_uuids(
        (
            *fallback_weights.keys(),
            *forecast_by_activity.keys(),
            *paid_by_activity.keys(),
        )
    )
    if not activity_ids:
        return {}
    if cash_still_to_pay <= _ZERO:
        return dict.fromkeys(activity_ids, _ZERO)

    positive_gaps = {
        aid: max(forecast_by_activity.get(aid, _ZERO) - paid_by_activity.get(aid, _ZERO), _ZERO) for aid in activity_ids
    }
    if sum(positive_gaps.values(), _ZERO) > _ZERO:
        return _split_by_weights(cash_still_to_pay, positive_gaps)
    return _split_by_weights(cash_still_to_pay, fallback_weights)


# ── Opening position builder (6.2) ──────────────────────────────────────────


def build_opening_position_inputs(
    *,
    commitment: CommitmentInput,
    as_of_date: date,
    certified: Decimal,
    paid: Decimal,
    retention_held: Decimal = _ZERO,
    opening_act_id: uuid.UUID | None = None,
    opening_invoice_id: uuid.UUID | None = None,
    opening_payment_id: uuid.UUID | None = None,
) -> tuple[ActInput | None, InvoiceInput | None, PaymentInput | None]:
    """Construct opening-position records for a running contract per budget-rules.md 6.2.

    - Mode ``acts``: creates an opening act (``cumulative_value=certified``,
      ``retention=retention_held``) and an opening payment (if ``paid != 0``).
    - Mode ``invoices``: creates an opening invoice (``net=certified``) and an
      opening payment (if ``paid != 0``).
    """
    act: ActInput | None = None
    invoice: InvoiceInput | None = None
    payment: PaymentInput | None = None

    if commitment.certification_mode == "acts":
        if certified != _ZERO or retention_held != _ZERO:
            act = ActInput(
                id=opening_act_id or uuid.uuid5(_DIRECT_COMMITMENT_NAMESPACE, f"open-act:{commitment.id}"),
                commitment_id=commitment.id,
                number="OPENING",
                act_date=as_of_date,
                cumulative_value=certified,
                retention=retention_held,
                advance_recovery=_ZERO,
                is_opening=True,
                status="confirmed",
            )
    elif commitment.certification_mode == "invoices":
        if certified != _ZERO:
            invoice = InvoiceInput(
                id=opening_invoice_id or uuid.uuid5(_DIRECT_COMMITMENT_NAMESPACE, f"open-inv:{commitment.id}"),
                commitment_id=commitment.id,
                act_id=None,
                number="OPENING",
                invoice_date=as_of_date,
                net=certified,
                vat=_ZERO,
                currency=commitment.currency,
                is_credit_note=certified < _ZERO,
                is_opening=True,
                status="confirmed",
            )
    else:
        raise ValueError(f"Unsupported certification_mode: {commitment.certification_mode!r}")

    if paid != _ZERO:
        paid_net, paid_vat, treatment = derive_payment_net_and_vat(
            gross=paid,
            vat_treatment="no_vat",
        )
        payment = PaymentInput(
            id=opening_payment_id or uuid.uuid5(_DIRECT_COMMITMENT_NAMESPACE, f"open-pay:{commitment.id}"),
            commitment_id=commitment.id,
            contragent_id=commitment.contragent_id,
            payment_date=as_of_date,
            gross=paid_net + paid_vat,
            net=paid_net,
            vat=paid_vat,
            vat_treatment=treatment,
            currency=commitment.currency,
            is_opening=True,
            status="confirmed",
        )

    return act, invoice, payment


# ── Section 6.3: Budget evaluation ──────────────────────────────────────────


def _resolve_default_rzp_kind_id(
    explicit_rzp_kind_id: uuid.UUID | None,
    area_kinds: Sequence[AreaKindInput],
) -> uuid.UUID | None:
    if explicit_rzp_kind_id is not None:
        return explicit_rzp_kind_id
    for kind in area_kinds:
        if kind.is_default_rzp:
            return kind.id
    for kind in area_kinds:
        if kind.code == "rzp_with_basement":
            return kind.id
    return None


def compute_budget_summary(
    *,
    version: BudgetVersionInput | None,
    lines: Sequence[BudgetLineInput],
    contingency: ContingencyInput | None,
    project_areas: Sequence[ProjectAreaInput],
    area_kinds: Sequence[AreaKindInput],
    rzp_area_kind_id: uuid.UUID | None,
) -> BudgetSummaryResult:
    """Evaluate a budget version's lines, effective RZP area, and contingency (6.3).

    - Draft versions follow live ``project_areas``.
    - Approved versions use ``line.basis_quantity_at_approval`` and
      ``version.rzp_area_at_approval`` frozen at approval time.
    """
    live_area_totals: dict[uuid.UUID, Decimal] = defaultdict(lambda: _ZERO)
    area_ids_by_kind: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for area in project_areas:
        live_area_totals[area.area_kind_id] += area.area_m2
        area_ids_by_kind[area.area_kind_id].append(area.id)

    resolved_rzp_kind_id = _resolve_default_rzp_kind_id(rzp_area_kind_id, area_kinds)

    if version is None:
        effective_rzp = live_area_totals.get(resolved_rzp_kind_id) if resolved_rzp_kind_id is not None else None
        return BudgetSummaryResult(
            version_id=None,
            status=None,
            effective_rzp_area=effective_rzp,
            lines=(),
            base_lines_total=_ZERO,
            contingency_pct=_ZERO,
            contingency_amount=_ZERO,
            budget_total=_ZERO,
            budget_per_m2_rzp=None,
            record_ids=RecordIds(),
        )

    is_approved = version.status == "approved"
    if is_approved:
        effective_rzp = version.rzp_area_at_approval
    elif resolved_rzp_kind_id is not None:
        effective_rzp = live_area_totals.get(resolved_rzp_kind_id, _ZERO)
    else:
        effective_rzp = None

    evaluated_lines: list[BudgetLineResult] = []
    base_total = _ZERO
    version_lines = [ln for ln in lines if ln.version_id == version.id]
    version_lines.sort(key=lambda ln: (ln.sort_order, str(ln.id)))

    for ln in version_lines:
        used_area_ids: list[uuid.UUID] = []
        if is_approved and ln.basis_quantity_at_approval is not None:
            qty = ln.basis_quantity_at_approval
            if ln.basis_type == "area_kinds":
                for kind_id in ln.basis_area_kind_ids:
                    used_area_ids.extend(area_ids_by_kind.get(kind_id, ()))
        elif ln.basis_type == "area_kinds":
            qty = _ZERO
            seen_kinds: set[uuid.UUID] = set()
            for kind_id in ln.basis_area_kind_ids:
                if kind_id in seen_kinds:
                    continue
                seen_kinds.add(kind_id)
                qty += live_area_totals.get(kind_id, _ZERO)
                used_area_ids.extend(area_ids_by_kind.get(kind_id, ()))
        else:
            qty = ln.basis_quantity if ln.basis_quantity is not None else _ZERO

        if ln.typed_amount is not None:
            amount = ln.typed_amount
            eff_rate = ln.rate if ln.rate is not None else (amount / qty if qty > _ZERO else None)
        else:
            eff_rate = ln.rate
            amount = (ln.rate if ln.rate is not None else _ZERO) * qty

        per_m2 = amount / effective_rzp if effective_rzp is not None and effective_rzp > _ZERO else None
        is_overridden = ln.source_rate is not None and eff_rate is not None and eff_rate != ln.source_rate

        rec_ids = RecordIds(
            budget_line_ids=(ln.id,),
            area_ids=_dedupe_uuids(used_area_ids),
        )
        evaluated_lines.append(
            BudgetLineResult(
                line_id=ln.id,
                version_id=ln.version_id,
                activity_id=ln.activity_id,
                label=ln.label,
                sort_order=ln.sort_order,
                basis_type=ln.basis_type,
                basis_area_kind_ids=tuple(ln.basis_area_kind_ids),
                basis_unit=ln.basis_unit,
                effective_basis_quantity=qty,
                rate=ln.rate,
                typed_amount=ln.typed_amount,
                effective_rate=eff_rate,
                amount=amount,
                per_m2_rzp=per_m2,
                source_rate=ln.source_rate,
                rate_source_type=ln.rate_source_type,
                rate_source_id=ln.rate_source_id,
                rate_source_label=ln.rate_source_label,
                note=ln.note,
                is_rate_overridden=is_overridden,
                record_ids=rec_ids,
            )
        )
        base_total += amount

    cont_pct = contingency.percentage if contingency is not None and contingency.version_id == version.id else _ZERO
    cont_amount = base_total * cont_pct / _HUNDRED
    budget_total = base_total + cont_amount
    budget_per_m2 = budget_total / effective_rzp if effective_rzp is not None and effective_rzp > _ZERO else None

    return BudgetSummaryResult(
        version_id=version.id,
        status=version.status,
        effective_rzp_area=effective_rzp,
        lines=tuple(evaluated_lines),
        base_lines_total=base_total,
        contingency_pct=cont_pct,
        contingency_amount=cont_amount,
        budget_total=budget_total,
        budget_per_m2_rzp=budget_per_m2,
        record_ids=merge_record_ids(ln.record_ids for ln in evaluated_lines),
    )


# ── Section 6.2: Per-commitment calculation ─────────────────────────────────


def _signed_invoice_net(inv: InvoiceInput, project_currency: str) -> Decimal:
    net_converted = convert_amount(inv.net, inv.currency, project_currency)
    if inv.is_credit_note:
        return -abs(net_converted)
    return net_converted


def _resolve_payment_net_in_project_currency(
    payment: PaymentInput,
    settlements_for_payment: Sequence[SettlementInput],
    invoices_by_id: Mapping[uuid.UUID, InvoiceInput],
    project_currency: str,
) -> tuple[Decimal | None, ReviewFlag | None]:
    """Return ``(net_in_project_currency, optional_review_flag)`` for a payment.

    Only confirmed payments count (6.1). Draft payments with no derivable VAT
    are flagged ``payment_needs_vat_review`` and return ``None``.
    """
    if payment.status == "void":
        return None, None

    if payment.status != "confirmed":
        has_invoice_settlement = any(s.invoice_id is not None for s in settlements_for_payment)
        if payment.net is None and payment.vat_treatment is None and not has_invoice_settlement:
            return None, ReviewFlag(
                code="payment_needs_vat_review",
                message="Draft payment has no invoice settlement and no explicit VAT treatment",
                commitment_id=payment.commitment_id,
                record_id=payment.id,
                record_kind="payment",
            )
        return None, None

    # Confirmed payment: prefer stored net; derive via 6.1 helper if absent.
    if payment.net is not None:
        return convert_amount(payment.net, payment.currency, project_currency), None

    shares: list[InvoiceSettlementShare] = []
    for s in settlements_for_payment:
        if s.invoice_id is None:
            continue
        inv = invoices_by_id.get(s.invoice_id)
        if inv is None or inv.status == "void":
            continue
        shares.append(
            InvoiceSettlementShare(
                settled_gross=s.amount,
                invoice_net=inv.net,
                invoice_vat=inv.vat,
            )
        )
    try:
        derived_net, _vat, _tr = derive_payment_net_and_vat(
            gross=payment.gross,
            vat_treatment=payment.vat_treatment,
            typed_vat_rate=payment.typed_vat_rate,
            invoice_settlements=shares,
        )
    except PaymentDerivationError as exc:
        return None, ReviewFlag(
            code="payment_missing_net",
            message=str(exc),
            commitment_id=payment.commitment_id,
            record_id=payment.id,
            record_kind="payment",
        )
    return convert_amount(derived_net, payment.currency, project_currency), None


def _act_sort_key(act: ActInput) -> tuple[date, int, Decimal, str, str]:
    """Chronological ordering for cumulative acts; opening acts sort before regular acts on the same date."""
    created_str = act.created_at.isoformat() if act.created_at is not None else ""
    return (act.act_date, 0 if act.is_opening else 1, act.cumulative_value, created_str, str(act.id))


def compute_commitment(
    commitment: CommitmentInput,
    *,
    project_currency: str,
    variations: Sequence[VariationInput],
    acts: Sequence[ActInput],
    invoices: Sequence[InvoiceInput],
    payments: Sequence[tuple[PaymentInput, Decimal]],
    commitment_allocations: Sequence[AllocationInput],
    act_allocations: Mapping[uuid.UUID, Sequence[AllocationInput]],
    invoice_allocations: Mapping[uuid.UUID, Sequence[AllocationInput]],
    payment_allocations: Mapping[uuid.UUID, Sequence[AllocationInput]],
    is_implicit_direct: bool = False,
) -> CommitmentResult:
    """Compute all section 6.2 quantities and activity splits for one confirmed commitment."""
    review_flags: list[ReviewFlag] = []
    commit_weights = _weights_from_allocations(commitment_allocations)

    is_direct = commitment.kind == "direct"

    # Variations & Contract Value V / Pending Vp
    counted_variation_ids: list[uuid.UUID] = []
    approved_var_sum = _ZERO
    pending_var_sum = _ZERO
    if not is_direct:
        base_value = convert_amount(commitment.value, commitment.currency, project_currency)
        for var in variations:
            if var.status == "approved":
                approved_var_sum += convert_amount(var.amount, commitment.currency, project_currency)
                counted_variation_ids.append(var.id)
            elif var.status == "pending" and var.include_in_forecast:
                pending_var_sum += convert_amount(var.amount, commitment.currency, project_currency)
                counted_variation_ids.append(var.id)
        value_v = base_value + approved_var_sum
    else:
        base_value = _ZERO
        value_v = _ZERO

    # Paid P and paid per activity
    paid_total = _ZERO
    paid_by_activity: dict[uuid.UUID, Decimal] = defaultdict(lambda: _ZERO)
    payment_ids_by_activity: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    counted_payment_ids: list[uuid.UUID] = []

    for pay, pay_net in payments:
        paid_total += pay_net
        counted_payment_ids.append(pay.id)
        p_allocs = payment_allocations.get(pay.id, ())
        for aid, share in _split_amount_by_allocations(pay_net, p_allocs, commit_weights).items():
            paid_by_activity[aid] += share
            if share != _ZERO:
                payment_ids_by_activity[aid].append(pay.id)

    # Confirmed acts and confirmed invoices for this commitment
    confirmed_acts = sorted((a for a in acts if a.status == "confirmed"), key=_act_sort_key)
    confirmed_invoices = [i for i in invoices if i.status == "confirmed"]

    # Invoiced I (information only in acts mode; basis of C in invoices mode)
    invoiced_total = _ZERO
    invoiced_by_activity: dict[uuid.UUID, Decimal] = defaultdict(lambda: _ZERO)
    invoice_ids_by_activity: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    counted_invoice_ids: list[uuid.UUID] = []

    for inv in confirmed_invoices:
        inv_net = _signed_invoice_net(inv, project_currency)
        invoiced_total += inv_net
        counted_invoice_ids.append(inv.id)
        i_allocs = invoice_allocations.get(inv.id, ())
        if not i_allocs and inv.act_id is not None:
            i_allocs = act_allocations.get(inv.act_id, ())
        for aid, share in _split_amount_by_allocations(inv_net, i_allocs, commit_weights).items():
            invoiced_by_activity[aid] += share
            if share != _ZERO:
                invoice_ids_by_activity[aid].append(inv.id)

    # Certified C, Retention Rt, and certification-mode anomaly flags
    certified_total = _ZERO
    retention_total = _ZERO
    latest_act_id: uuid.UUID | None = None
    certified_by_activity: dict[uuid.UUID, Decimal] = defaultdict(lambda: _ZERO)
    act_ids_by_activity: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    counted_act_ids: list[uuid.UUID] = []

    if is_direct:
        certified_total = paid_total
        for aid, p_share in paid_by_activity.items():
            certified_by_activity[aid] = p_share
    elif commitment.certification_mode == "acts":
        # Flag any confirmed invoice on an acts-mode commitment with no linked act
        for inv in confirmed_invoices:
            if inv.act_id is None:
                review_flags.append(
                    ReviewFlag(
                        code="invoice_without_act",
                        message=f"Invoice {inv.number or inv.id} on acts-mode commitment has no linked act",
                        commitment_id=commitment.id,
                        record_id=inv.id,
                        record_kind="invoice",
                    )
                )
        if confirmed_acts:
            latest_act = confirmed_acts[-1]
            latest_act_id = latest_act.id
            counted_act_ids = [a.id for a in confirmed_acts]
            certified_total = convert_amount(latest_act.cumulative_value, commitment.currency, project_currency)
            retention_total = convert_amount(latest_act.retention, commitment.currency, project_currency)
            latest_allocs = act_allocations.get(latest_act.id, ())
            for aid, share in _split_amount_by_allocations(certified_total, latest_allocs, commit_weights).items():
                certified_by_activity[aid] += share
                if share != _ZERO:
                    act_ids_by_activity[aid].extend(counted_act_ids)
    elif commitment.certification_mode == "invoices":
        # Flag any confirmed act recorded on an invoices-mode commitment
        for act in confirmed_acts:
            review_flags.append(
                ReviewFlag(
                    code="act_on_invoices_mode",
                    message=f"Act {act.number or act.id} recorded on invoices-mode commitment does not count",
                    commitment_id=commitment.id,
                    record_id=act.id,
                    record_kind="act",
                )
            )
        certified_total = invoiced_total
        for aid, i_share in invoiced_by_activity.items():
            certified_by_activity[aid] = i_share
    else:
        raise ValueError(f"Unsupported certification_mode: {commitment.certification_mode!r}")

    # Commitment-level balances (6.2 / R14)
    unpaid = max(certified_total - paid_total, _ZERO)
    advance_outstanding = max(paid_total - certified_total, _ZERO)
    if is_direct:
        forecast = certified_total
    else:
        forecast = max(value_v + pending_var_sum, certified_total)
    remaining_work = forecast - certified_total
    cash_still_to_pay = max(forecast - paid_total, _ZERO)
    is_overpaid = paid_total > forecast
    if is_overpaid:
        review_flags.append(
            ReviewFlag(
                code="commitment_overpaid",
                message=f"Commitment {commitment.number or commitment.id} paid ({paid_total}) exceeds forecast ({forecast})",
                commitment_id=commitment.id,
                record_id=commitment.id,
                record_kind="commitment",
            )
        )

    # Distribute commitment quantities to activities
    all_activity_ids = _dedupe_uuids(
        (
            *commit_weights.keys(),
            *certified_by_activity.keys(),
            *invoiced_by_activity.keys(),
            *paid_by_activity.keys(),
        )
    )

    committed_by_activity = _split_by_weights(value_v, commit_weights) if not is_direct else {}
    if is_direct:
        forecast_by_activity = dict(certified_by_activity)
    elif certified_total > value_v + pending_var_sum:
        forecast_by_activity = {aid: certified_by_activity.get(aid, _ZERO) for aid in all_activity_ids}
    else:
        forecast_by_activity = _split_by_weights(forecast, commit_weights)
        if not forecast_by_activity and all_activity_ids:
            # Commitment with forecast > 0 but allocations only on child records
            fallback = {aid: max(certified_by_activity.get(aid, _ZERO), _ZERO) for aid in all_activity_ids}
            forecast_by_activity = _split_by_weights(forecast, fallback)

    balance_shares = distribute_commitment_balances_to_activities(
        unpaid=unpaid,
        advance_outstanding=advance_outstanding,
        retention=retention_total,
        certified_by_activity=certified_by_activity,
        paid_by_activity=paid_by_activity,
        commitment_weights=commit_weights,
    )

    cash_by_activity = _distribute_cash_still_to_pay(
        cash_still_to_pay,
        forecast_by_activity,
        paid_by_activity,
        commit_weights,
    )

    by_activity: dict[uuid.UUID, CommitmentActivityBreakdown] = {}
    for aid in all_activity_ids:
        a_committed = committed_by_activity.get(aid, _ZERO)
        a_certified = certified_by_activity.get(aid, _ZERO)
        a_invoiced = invoiced_by_activity.get(aid, _ZERO)
        a_paid = paid_by_activity.get(aid, _ZERO)
        a_bal = balance_shares.get(
            aid,
            ActivityBalanceShare(activity_id=aid, unpaid=_ZERO, advance_outstanding=_ZERO, retention=_ZERO),
        )
        a_forecast = forecast_by_activity.get(aid, _ZERO)
        a_remaining = a_forecast - a_certified
        a_cash = cash_by_activity.get(aid, _ZERO)
        a_record_ids = RecordIds(
            commitment_ids=() if is_implicit_direct else (commitment.id,),
            variation_ids=tuple(counted_variation_ids),
            act_ids=_dedupe_uuids(act_ids_by_activity.get(aid, ())),
            invoice_ids=_dedupe_uuids(invoice_ids_by_activity.get(aid, ())),
            payment_ids=_dedupe_uuids(payment_ids_by_activity.get(aid, ())),
        )
        by_activity[aid] = CommitmentActivityBreakdown(
            activity_id=aid,
            committed=a_committed,
            certified=a_certified,
            invoiced=a_invoiced,
            paid=a_paid,
            unpaid=a_bal.unpaid,
            advance_outstanding=a_bal.advance_outstanding,
            retention=a_bal.retention,
            forecast=a_forecast,
            remaining_work=a_remaining,
            cash_still_to_pay=a_cash,
            record_ids=a_record_ids,
        )

    commitment_record_ids = RecordIds(
        commitment_ids=() if is_implicit_direct else (commitment.id,),
        variation_ids=tuple(counted_variation_ids),
        act_ids=tuple(counted_act_ids),
        invoice_ids=tuple(counted_invoice_ids),
        payment_ids=tuple(counted_payment_ids),
    )

    return CommitmentResult(
        commitment_id=commitment.id,
        kind=commitment.kind,
        certification_mode=commitment.certification_mode,
        number=commitment.number,
        contragent_id=commitment.contragent_id,
        is_implicit_direct=is_implicit_direct,
        payment_term_days=commitment.payment_term_days,
        base_value=base_value,
        approved_variations=approved_var_sum,
        value=value_v,
        pending_in_forecast=pending_var_sum,
        certified=certified_total,
        invoiced=invoiced_total,
        paid=paid_total,
        retention=retention_total,
        unpaid=unpaid,
        advance_outstanding=advance_outstanding,
        forecast=forecast,
        remaining_work=remaining_work,
        cash_still_to_pay=cash_still_to_pay,
        is_overpaid=is_overpaid,
        latest_act_id=latest_act_id,
        by_activity=by_activity,
        review_flags=tuple(review_flags),
        record_ids=commitment_record_ids,
    )


# ── Section 6.3: Monthly cash flow ──────────────────────────────────────────


def _month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def _month_range(start: date, end: date) -> list[str]:
    if start > end:
        return [_month_key(start)]
    months: list[str] = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        months.append(f"{year:04d}-{month:02d}")
        if month == 12:
            year += 1
            month = 1
        else:
            month += 1
    return months


def _schedule_commitment_unpaid_due_months(
    c_result: CommitmentResult,
    *,
    commitment: CommitmentInput | None,
    confirmed_acts: Sequence[ActInput],
    confirmed_invoices: Sequence[InvoiceInput],
    project_currency: str,
) -> list[tuple[str, Decimal, uuid.UUID | None, str]]:
    """Map a commitment's ``unpaid`` balance to due months ``(month, amount, rec_id, kind)``.

    Per budget-rules.md 6.3: unpaid acts land in ``month(act_date + payment_term_days)``
    (default 30 days). For ``invoices`` mode, unpaid invoices land in
    ``month(invoice_date + payment_term_days)``.
    """
    remaining = c_result.unpaid
    if remaining <= _ZERO or commitment is None:
        return []

    term = timedelta(days=commitment.payment_term_days if commitment.payment_term_days >= 0 else 30)
    scheduled: list[tuple[str, Decimal, uuid.UUID | None, str]] = []

    if commitment.certification_mode == "acts":
        ordered = sorted((a for a in confirmed_acts if a.status == "confirmed"), key=_act_sort_key)
        # Incremental value of each cumulative act, walking backwards from latest
        prev_cum = _ZERO
        increments: list[tuple[ActInput, Decimal]] = []
        for act in ordered:
            cum = convert_amount(act.cumulative_value, commitment.currency, project_currency)
            inc = max(cum - prev_cum, _ZERO)
            increments.append((act, inc))
            prev_cum = cum
        for act, inc in reversed(increments):
            if remaining <= _ZERO:
                break
            take = min(remaining, inc) if inc > _ZERO else _ZERO
            if take > _ZERO:
                scheduled.append((_month_key(act.act_date + term), take, act.id, "act"))
                remaining -= take
        if remaining > _ZERO and ordered:
            latest = ordered[-1]
            scheduled.append((_month_key(latest.act_date + term), remaining, latest.id, "act"))
    elif commitment.certification_mode == "invoices":
        ordered_inv = sorted(
            (i for i in confirmed_invoices if i.status == "confirmed" and not i.is_credit_note),
            key=lambda i: (i.invoice_date, str(i.id)),
        )
        for inv in reversed(ordered_inv):
            if remaining <= _ZERO:
                break
            inv_net = max(_signed_invoice_net(inv, project_currency), _ZERO)
            take = min(remaining, inv_net)
            if take > _ZERO:
                scheduled.append((_month_key(inv.invoice_date + term), take, inv.id, "invoice"))
                remaining -= take
        if remaining > _ZERO and ordered_inv:
            latest_inv = ordered_inv[-1]
            scheduled.append((_month_key(latest_inv.invoice_date + term), remaining, latest_inv.id, "invoice"))

    return scheduled


def compute_monthly_cash_flow(
    *,
    confirmed_payments: Sequence[tuple[PaymentInput, Decimal]],
    commitment_results: Sequence[CommitmentResult],
    commitments_by_id: Mapping[uuid.UUID, CommitmentInput],
    acts_by_commitment: Mapping[uuid.UUID, Sequence[ActInput]],
    invoices_by_commitment: Mapping[uuid.UUID, Sequence[InvoiceInput]],
    estimates: Sequence[EstimateInput],
    project_currency: str,
    total_cash_still_to_pay: Decimal,
    start_date: date | None,
    end_date: date | None,
    planned_months: Sequence[str] | None = None,
    as_of_date: date | None = None,
) -> CashFlowResult:
    """Compute monthly actual and planned cash flow per budget-rules.md 6.3."""
    actual_by_month: dict[str, Decimal] = defaultdict(lambda: _ZERO)
    actual_ids_by_month: dict[str, list[uuid.UUID]] = defaultdict(list)

    latest_date: date | None = as_of_date
    for pay, pay_net in confirmed_payments:
        m = _month_key(pay.payment_date)
        actual_by_month[m] += pay_net
        actual_ids_by_month[m].append(pay.id)
        if latest_date is None or pay.payment_date > latest_date:
            latest_date = pay.payment_date

    due_by_month: dict[str, Decimal] = defaultdict(lambda: _ZERO)
    due_act_ids: dict[str, list[uuid.UUID]] = defaultdict(list)
    due_inv_ids: dict[str, list[uuid.UUID]] = defaultdict(list)
    due_commit_ids: dict[str, list[uuid.UUID]] = defaultdict(list)
    total_due_scheduled = _ZERO

    for c_res in commitment_results:
        if c_res.unpaid <= _ZERO or c_res.is_implicit_direct:
            continue
        c_in = commitments_by_id.get(c_res.commitment_id)
        sched = _schedule_commitment_unpaid_due_months(
            c_res,
            commitment=c_in,
            confirmed_acts=acts_by_commitment.get(c_res.commitment_id, ()),
            confirmed_invoices=invoices_by_commitment.get(c_res.commitment_id, ()),
            project_currency=project_currency,
        )
        for m, amt, rec_id, rec_kind in sched:
            due_by_month[m] += amt
            total_due_scheduled += amt
            due_commit_ids[m].append(c_res.commitment_id)
            if rec_id is not None:
                if rec_kind == "act":
                    due_act_ids[m].append(rec_id)
                elif rec_kind == "invoice":
                    due_inv_ids[m].append(rec_id)

    # Spread the remaining cash still to pay (remaining work + estimates) evenly
    rest_to_spread = max(total_cash_still_to_pay - total_due_scheduled, _ZERO)
    spread_by_month: dict[str, Decimal] = defaultdict(lambda: _ZERO)
    unscheduled_planned = _ZERO

    spread_commit_ids = tuple(
        c.commitment_id for c in commitment_results if not c.is_implicit_direct and c.remaining_work > _ZERO
    )
    spread_estimate_ids = tuple(e.id for e in estimates if e.status == "confirmed" and e.amount > _ZERO)

    target_months: list[str] = []
    if planned_months:
        target_months = list(dict.fromkeys(planned_months))
    elif end_date is not None:
        anchor = as_of_date or latest_date or start_date or end_date
        target_months = _month_range(anchor, end_date)
    elif as_of_date is not None:
        target_months = [_month_key(as_of_date)]

    if rest_to_spread > _ZERO:
        if target_months:
            n = len(target_months)
            n_dec = Decimal(n)
            allocated = _ZERO
            for idx, m in enumerate(target_months):
                if idx == n - 1:
                    share = rest_to_spread - allocated
                else:
                    share = (rest_to_spread / n_dec).quantize(_INTERNAL_SCALE, rounding=ROUND_HALF_UP)
                    allocated += share
                spread_by_month[m] += share
        else:
            unscheduled_planned = rest_to_spread

    all_months = sorted({*actual_by_month.keys(), *due_by_month.keys(), *spread_by_month.keys()})
    buckets: list[MonthlyCashFlowBucket] = []
    total_actual = _ZERO
    total_planned = _ZERO

    for m in all_months:
        act_amt = actual_by_month.get(m, _ZERO)
        due_amt = due_by_month.get(m, _ZERO)
        spr_amt = spread_by_month.get(m, _ZERO)
        plan_amt = due_amt + spr_amt
        total_actual += act_amt
        total_planned += plan_amt

        p_commits = list(due_commit_ids.get(m, ()))
        p_estimates: list[uuid.UUID] = []
        if spr_amt > _ZERO:
            p_commits.extend(spread_commit_ids)
            p_estimates.extend(spread_estimate_ids)

        buckets.append(
            MonthlyCashFlowBucket(
                month=m,
                actual=act_amt,
                planned=plan_amt,
                planned_due_unpaid=due_amt,
                planned_spread=spr_amt,
                actual_payment_ids=_dedupe_uuids(actual_ids_by_month.get(m, ())),
                planned_record_ids=RecordIds(
                    commitment_ids=_dedupe_uuids(p_commits),
                    act_ids=_dedupe_uuids(due_act_ids.get(m, ())),
                    invoice_ids=_dedupe_uuids(due_inv_ids.get(m, ())),
                    estimate_ids=_dedupe_uuids(p_estimates),
                ),
            )
        )

    return CashFlowResult(
        months=tuple(buckets),
        total_actual=total_actual,
        total_planned=total_planned,
        unscheduled_planned=unscheduled_planned,
    )


# ── Section 6.3: Actual rates ───────────────────────────────────────────────


def _compute_actual_rates(
    *,
    activities: Mapping[uuid.UUID, ActivityResult],
    commitment_results: Sequence[CommitmentResult],
    allocations: Sequence[AllocationInput],
    estimates_by_activity: Mapping[uuid.UUID, Sequence[EstimateInput]],
    effective_rzp_area: Decimal | None,
    status_label: RateStatusLabel,
) -> dict[uuid.UUID, ActivityActualRate]:
    """Compute activity-level and (when eligible) line-level actual/forecast rates (6.3)."""
    allocs_by_activity: dict[uuid.UUID, list[AllocationInput]] = defaultdict(list)
    allocs_by_commitment_activity: dict[tuple[uuid.UUID, uuid.UUID], list[AllocationInput]] = defaultdict(list)
    for alloc in allocations:
        allocs_by_activity[alloc.activity_id].append(alloc)
        if alloc.commitment_id is not None:
            allocs_by_commitment_activity[(alloc.commitment_id, alloc.activity_id)].append(alloc)

    rates: dict[uuid.UUID, ActivityActualRate] = {}
    for aid, act in activities.items():
        if not act.budget_lines and act.forecast == _ZERO:
            continue

        unit_rate = (
            act.forecast / act.shared_basis_quantity
            if act.shared_basis_quantity is not None and act.shared_basis_quantity > _ZERO
            else None
        )
        rzp_rate = (
            act.forecast / effective_rzp_area if effective_rzp_area is not None and effective_rzp_area > _ZERO else None
        )

        # Per-line rates only when EVERY allocation for this activity names a budget line
        act_allocs = allocs_by_activity.get(aid, ())
        has_unlined_estimates = bool(estimates_by_activity.get(aid))
        per_line_rates: list[BudgetLineActualRate] = []

        if (
            act.budget_lines
            and act_allocs
            and not has_unlined_estimates
            and all(a.budget_line_id is not None for a in act_allocs)
        ):
            line_forecast: dict[uuid.UUID, Decimal] = defaultdict(lambda: _ZERO)
            line_records: dict[uuid.UUID, list[RecordIds]] = defaultdict(list)
            for c_res in commitment_results:
                breakdown = c_res.by_activity.get(aid)
                if breakdown is None:
                    continue
                c_allocs = allocs_by_commitment_activity.get((c_res.commitment_id, aid), ())
                if not c_allocs:
                    # Direct payment or act/invoice-only allocations for this activity
                    c_allocs = [
                        a
                        for a in act_allocs
                        if (a.payment_id in c_res.record_ids.payment_ids)
                        or (a.act_id in c_res.record_ids.act_ids)
                        or (a.invoice_id in c_res.record_ids.invoice_ids)
                    ]
                line_weights: dict[uuid.UUID, Decimal] = defaultdict(lambda: _ZERO)
                for a in c_allocs:
                    if a.budget_line_id is None:
                        continue
                    w = abs(a.percentage if a.percentage is not None else (a.amount or _ZERO))
                    line_weights[a.budget_line_id] += w
                for bl_id, share in _split_by_weights(breakdown.forecast, line_weights).items():
                    line_forecast[bl_id] += share
                    line_records[bl_id].append(breakdown.record_ids)

            for bl in act.budget_lines:
                bl_fc = line_forecast.get(bl.line_id, _ZERO)
                bl_unit_rate = bl_fc / bl.effective_basis_quantity if bl.effective_basis_quantity > _ZERO else None
                bl_rzp_rate = (
                    bl_fc / effective_rzp_area
                    if effective_rzp_area is not None and effective_rzp_area > _ZERO
                    else None
                )
                per_line_rates.append(
                    BudgetLineActualRate(
                        budget_line_id=bl.line_id,
                        activity_id=aid,
                        label=bl.label,
                        basis_quantity=bl.effective_basis_quantity,
                        basis_unit=bl.basis_unit,
                        forecast_amount=bl_fc,
                        rate_per_unit=bl_unit_rate,
                        rate_per_m2_rzp=bl_rzp_rate,
                        status_label=status_label,
                        record_ids=merge_record_ids((bl.record_ids, *line_records.get(bl.line_id, ()))),
                    )
                )

        rates[aid] = ActivityActualRate(
            activity_id=aid,
            code=act.code,
            name=act.name,
            forecast_amount=act.forecast,
            basis_quantity=act.shared_basis_quantity,
            basis_unit=act.shared_basis_unit,
            rate_per_unit=unit_rate,
            rate_per_m2_rzp=rzp_rate,
            status_label=status_label,
            per_line_rates=tuple(per_line_rates),
            record_ids=act.record_ids,
        )

    return rates


# ── Top-level project & portfolio calculation functions ─────────────────────


def _shared_basis_for_lines(
    lines: Sequence[BudgetLineResult],
) -> tuple[Decimal | None, Decimal | None, str | None]:
    """Return ``(single_unit_rate, shared_basis_quantity, shared_basis_unit)`` for an activity's lines.

    Per budget-rules.md 6.3: rate per unit is shown on an activity ONLY when
    every budget line on that activity shares one measurement basis.
    """
    if not lines:
        return None, None, None

    signatures: set[tuple[str, tuple[str, ...]]] = set()
    for ln in lines:
        if ln.basis_type == "area_kinds":
            signatures.add(("area_kinds", tuple(sorted(str(k) for k in ln.basis_area_kind_ids))))
        else:
            signatures.add(("quantity", ((ln.basis_unit or "").strip().lower(),)))

    if len(signatures) != 1:
        return None, None, None

    total_amount = sum((ln.amount for ln in lines), _ZERO)
    first = lines[0]
    unit: str | None
    if first.basis_type == "area_kinds":
        # All lines measure the same area-kind set; shared quantity is that single area sum.
        qty = first.effective_basis_quantity
        unit = "m2"
    else:
        qty = sum((ln.effective_basis_quantity for ln in lines), _ZERO)
        unit = first.basis_unit

    unit_rate = total_amount / qty if qty > _ZERO else None
    return unit_rate, qty, unit


def calculate_project(inputs: ProjectCalcInput) -> ProjectCalculationResult:
    """Run the full PM Control calculation engine over loaded project rows (6.1-6.3)."""
    project_currency = (inputs.project_currency or EURO).strip().upper()
    rate_status: RateStatusLabel = "final" if inputs.is_complete else "forecast"

    # 1. Budget summary (draft on live areas, approved on frozen quantities/RZP)
    budget = compute_budget_summary(
        version=inputs.budget_version,
        lines=inputs.budget_lines,
        contingency=inputs.contingency,
        project_areas=inputs.project_areas,
        area_kinds=inputs.area_kinds,
        rzp_area_kind_id=inputs.rzp_area_kind_id,
    )
    effective_rzp = budget.effective_rzp_area

    # Index lookup maps once (O(N))
    invoices_by_id: dict[uuid.UUID, InvoiceInput] = {inv.id: inv for inv in inputs.invoices}
    settlements_by_payment: dict[uuid.UUID, list[SettlementInput]] = defaultdict(list)
    for s in inputs.settlements:
        settlements_by_payment[s.payment_id].append(s)

    variations_by_commitment: dict[uuid.UUID, list[VariationInput]] = defaultdict(list)
    for v in inputs.variations:
        variations_by_commitment[v.commitment_id].append(v)

    acts_by_commitment: dict[uuid.UUID, list[ActInput]] = defaultdict(list)
    for a in inputs.acts:
        acts_by_commitment[a.commitment_id].append(a)

    invoices_by_commitment: dict[uuid.UUID, list[InvoiceInput]] = defaultdict(list)
    for inv in inputs.invoices:
        if inv.commitment_id is not None:
            invoices_by_commitment[inv.commitment_id].append(inv)

    allocs_by_commitment: dict[uuid.UUID, list[AllocationInput]] = defaultdict(list)
    allocs_by_act: dict[uuid.UUID, list[AllocationInput]] = defaultdict(list)
    allocs_by_invoice: dict[uuid.UUID, list[AllocationInput]] = defaultdict(list)
    allocs_by_payment: dict[uuid.UUID, list[AllocationInput]] = defaultdict(list)
    for alloc in inputs.allocations:
        if alloc.commitment_id is not None:
            allocs_by_commitment[alloc.commitment_id].append(alloc)
        elif alloc.act_id is not None:
            allocs_by_act[alloc.act_id].append(alloc)
        elif alloc.invoice_id is not None:
            allocs_by_invoice[alloc.invoice_id].append(alloc)
        elif alloc.payment_id is not None:
            allocs_by_payment[alloc.payment_id].append(alloc)

    # 2. Active (confirmed, non-superseded) commitments (6.2)
    confirmed_commitments = [c for c in inputs.commitments if c.status == "confirmed"]
    superseded_ids: set[uuid.UUID] = {c.supersedes_id for c in confirmed_commitments if c.supersedes_id is not None}
    active_commitments = [c for c in confirmed_commitments if c.id not in superseded_ids]
    commitments_by_id: dict[uuid.UUID, CommitmentInput] = {c.id: c for c in active_commitments}

    # 3. Resolve payments: commitment-linked, direct-to-activity, or unallocated
    review_flags: list[ReviewFlag] = []
    payments_by_commitment: dict[uuid.UUID, list[tuple[PaymentInput, Decimal]]] = defaultdict(list)
    direct_payment_groups: dict[tuple[uuid.UUID | None, uuid.UUID], list[tuple[PaymentInput, Decimal]]] = defaultdict(
        list
    )
    unallocated_paid = _ZERO
    unallocated_payment_ids: list[uuid.UUID] = []
    all_counted_payments: list[tuple[PaymentInput, Decimal]] = []

    for pay in inputs.payments:
        pay_net, flag = _resolve_payment_net_in_project_currency(
            pay,
            settlements_by_payment.get(pay.id, ()),
            invoices_by_id,
            project_currency,
        )
        if flag is not None:
            review_flags.append(flag)
        if pay_net is None:
            continue

        all_counted_payments.append((pay, pay_net))

        if pay.commitment_id is not None and pay.commitment_id in commitments_by_id:
            payments_by_commitment[pay.commitment_id].append((pay, pay_net))
            continue

        # No active commitment: split across payment allocations into direct commitments per (contragent, activity),
        # or send to unallocated row if no activity allocation exists (Cases 9 & 10).
        p_allocs = allocs_by_payment.get(pay.id, ())
        if p_allocs:
            shares = _split_amount_by_allocations(pay_net, p_allocs)
            for aid, share in shares.items():
                if share != _ZERO:
                    direct_payment_groups[(pay.contragent_id, aid)].append((pay, share))
        else:
            unallocated_paid += pay_net
            unallocated_payment_ids.append(pay.id)

    # 4. Compute every explicit commitment + implicit direct commitment
    commitment_results: list[CommitmentResult] = []
    for comm in active_commitments:
        res = compute_commitment(
            comm,
            project_currency=project_currency,
            variations=variations_by_commitment.get(comm.id, ()),
            acts=acts_by_commitment.get(comm.id, ()),
            invoices=invoices_by_commitment.get(comm.id, ()),
            payments=payments_by_commitment.get(comm.id, ()),
            commitment_allocations=allocs_by_commitment.get(comm.id, ()),
            act_allocations=allocs_by_act,
            invoice_allocations=allocs_by_invoice,
            payment_allocations=allocs_by_payment,
            is_implicit_direct=False,
        )
        commitment_results.append(res)
        review_flags.extend(res.review_flags)

    for (contragent_id, activity_id), group_payments in sorted(
        direct_payment_groups.items(),
        key=lambda item: (str(item[0][0] or ""), str(item[0][1])),
    ):
        synth_id = uuid.uuid5(
            _DIRECT_COMMITMENT_NAMESPACE,
            f"direct:{inputs.project_id}:{contragent_id}:{activity_id}",
        )
        synth_commitment = CommitmentInput(
            id=synth_id,
            kind="direct",
            certification_mode="acts",
            number="",
            contragent_id=contragent_id,
            value=_ZERO,
            currency=project_currency,
            status="confirmed",
        )
        synth_alloc = (
            AllocationInput(
                id=uuid.uuid5(_DIRECT_COMMITMENT_NAMESPACE, f"direct-alloc:{synth_id}"),
                activity_id=activity_id,
                commitment_id=synth_id,
                percentage=_HUNDRED,
            ),
        )
        # Payment shares in group_payments are already scoped to this single activity
        direct_pay_allocs = {pay.id: synth_alloc for pay, _ in group_payments}
        res = compute_commitment(
            synth_commitment,
            project_currency=project_currency,
            variations=(),
            acts=(),
            invoices=(),
            payments=group_payments,
            commitment_allocations=synth_alloc,
            act_allocations={},
            invoice_allocations={},
            payment_allocations=direct_pay_allocs,
            is_implicit_direct=True,
        )
        commitment_results.append(res)
        review_flags.extend(res.review_flags)

    # 5. Aggregate own-level figures per activity
    activities_by_id: dict[uuid.UUID, ActivityInput] = {a.id: a for a in inputs.activities}

    # Ensure every activity referenced by lines, commitments, or estimates is represented
    budget_lines_by_activity: dict[uuid.UUID, list[BudgetLineResult]] = defaultdict(list)
    for bl in budget.lines:
        budget_lines_by_activity[bl.activity_id].append(bl)
        if bl.activity_id not in activities_by_id:
            activities_by_id[bl.activity_id] = ActivityInput(
                id=bl.activity_id,
                code=str(bl.activity_id),
                name=str(bl.activity_id),
            )

    estimates_by_activity: dict[uuid.UUID, list[EstimateInput]] = defaultdict(list)
    for est in inputs.estimates:
        if est.status != "confirmed":
            continue
        estimates_by_activity[est.activity_id].append(est)
        if est.activity_id not in activities_by_id:
            activities_by_id[est.activity_id] = ActivityInput(
                id=est.activity_id,
                code=str(est.activity_id),
                name=str(est.activity_id),
            )

    for c_res in commitment_results:
        for aid in c_res.by_activity:
            if aid not in activities_by_id:
                activities_by_id[aid] = ActivityInput(id=aid, code=str(aid), name=str(aid))

    # Build activity tree (preserving catalogue order)
    children_by_parent: dict[uuid.UUID | None, list[uuid.UUID]] = defaultdict(list)
    sorted_acts = sorted(activities_by_id.values(), key=lambda a: (a.sort_order, a.code, str(a.id)))
    for act in sorted_acts:
        parent_key = act.parent_id if act.parent_id in activities_by_id else None
        children_by_parent[parent_key].append(act.id)

    # Direct per-activity accumulators
    own_committed: dict[uuid.UUID, Decimal] = defaultdict(lambda: _ZERO)
    own_certified: dict[uuid.UUID, Decimal] = defaultdict(lambda: _ZERO)
    own_invoiced: dict[uuid.UUID, Decimal] = defaultdict(lambda: _ZERO)
    own_paid: dict[uuid.UUID, Decimal] = defaultdict(lambda: _ZERO)
    own_unpaid: dict[uuid.UUID, Decimal] = defaultdict(lambda: _ZERO)
    own_advance: dict[uuid.UUID, Decimal] = defaultdict(lambda: _ZERO)
    own_retention: dict[uuid.UUID, Decimal] = defaultdict(lambda: _ZERO)
    own_forecast: dict[uuid.UUID, Decimal] = defaultdict(lambda: _ZERO)
    own_cash_to_pay: dict[uuid.UUID, Decimal] = defaultdict(lambda: _ZERO)
    own_has_contract_or_award: set[uuid.UUID] = set()
    own_records: dict[uuid.UUID, list[RecordIds]] = defaultdict(list)

    for c_res in commitment_results:
        for aid, br in c_res.by_activity.items():
            own_committed[aid] += br.committed
            own_certified[aid] += br.certified
            own_invoiced[aid] += br.invoiced
            own_paid[aid] += br.paid
            own_unpaid[aid] += br.unpaid
            own_advance[aid] += br.advance_outstanding
            own_retention[aid] += br.retention
            own_forecast[aid] += br.forecast
            own_cash_to_pay[aid] += br.cash_still_to_pay
            own_records[aid].append(br.record_ids)
            if c_res.kind in ("contract", "award"):
                own_has_contract_or_award.add(aid)

    own_estimate: dict[uuid.UUID, Decimal] = defaultdict(lambda: _ZERO)
    for aid, est_list in estimates_by_activity.items():
        est_ids: list[uuid.UUID] = []
        for est in est_list:
            amt = convert_amount(est.amount, est.currency, project_currency)
            own_estimate[aid] += amt
            own_forecast[aid] += amt
            own_cash_to_pay[aid] += amt
            est_ids.append(est.id)
        if est_ids:
            own_records[aid].append(RecordIds(estimate_ids=tuple(est_ids)))

    # Bottom-up tree roll-up (parents equal sum of children for every quantity)
    results_by_activity: dict[uuid.UUID, ActivityResult] = {}
    has_commitment_in_subtree: dict[uuid.UUID, bool] = {}

    def _compute_node(aid: uuid.UUID, visiting: set[uuid.UUID]) -> ActivityResult:
        if aid in results_by_activity:
            return results_by_activity[aid]

        act_in = activities_by_id[aid]
        child_ids = [cid for cid in children_by_parent.get(aid, ()) if cid not in visiting]
        visiting.add(aid)
        child_results = [_compute_node(cid, visiting) for cid in child_ids]
        visiting.remove(aid)

        act_lines = tuple(budget_lines_by_activity.get(aid, ()))
        own_budget = sum((ln.amount for ln in act_lines), _ZERO)
        own_line_records = [ln.record_ids for ln in act_lines]

        budget_amt = own_budget + sum((c.budget for c in child_results), _ZERO)
        committed_amt = own_committed[aid] + sum((c.committed for c in child_results), _ZERO)
        certified_amt = own_certified[aid] + sum((c.certified for c in child_results), _ZERO)
        invoiced_amt = own_invoiced[aid] + sum((c.invoiced for c in child_results), _ZERO)
        paid_amt = own_paid[aid] + sum((c.paid for c in child_results), _ZERO)
        unpaid_amt = own_unpaid[aid] + sum((c.unpaid for c in child_results), _ZERO)
        advance_amt = own_advance[aid] + sum((c.advance_outstanding for c in child_results), _ZERO)
        retention_amt = own_retention[aid] + sum((c.retention for c in child_results), _ZERO)
        estimate_amt = own_estimate[aid] + sum((c.estimate for c in child_results), _ZERO)
        forecast_amt = own_forecast[aid] + sum((c.forecast for c in child_results), _ZERO)
        remaining_amt = (own_forecast[aid] - own_certified[aid]) + sum((c.remaining_work for c in child_results), _ZERO)
        cash_amt = own_cash_to_pay[aid] + sum((c.cash_still_to_pay for c in child_results), _ZERO)
        variance_amt = (own_budget - own_forecast[aid]) + sum((c.variance for c in child_results), _ZERO)
        saving_amt = max(variance_amt, _ZERO)
        overrun_amt = max(-variance_amt, _ZERO)

        subtree_has_comm = (aid in own_has_contract_or_award) or any(
            has_commitment_in_subtree.get(c.activity_id, False) for c in child_results
        )
        has_commitment_in_subtree[aid] = subtree_has_comm
        if not child_results:
            proc_saving: Decimal | None = budget_amt - committed_amt if aid in own_has_contract_or_award else None
        elif subtree_has_comm:
            own_ps = own_budget - own_committed[aid] if aid in own_has_contract_or_award else _ZERO
            proc_saving = own_ps + sum(
                (c.procurement_saving for c in child_results if c.procurement_saving is not None),
                _ZERO,
            )
        else:
            proc_saving = None

        # Drawer overruns on parent nodes: surface every descendant overrun even when net parent variance >= 0
        drawer_overruns: list[OverrunItem] = []
        for child in child_results:
            if child.is_leaf:
                if child.overrun > _ZERO:
                    drawer_overruns.append(
                        OverrunItem(
                            activity_id=child.activity_id,
                            activity_code=child.code,
                            activity_name=child.name,
                            overrun=child.overrun,
                        )
                    )
            else:
                drawer_overruns.extend(child.drawer_overruns)

        single_unit_rate, shared_qty, shared_unit = _shared_basis_for_lines(act_lines)
        budget_per_m2 = budget_amt / effective_rzp if effective_rzp is not None and effective_rzp > _ZERO else None
        forecast_per_m2 = forecast_amt / effective_rzp if effective_rzp is not None and effective_rzp > _ZERO else None

        rec_ids = merge_record_ids(
            (
                *own_line_records,
                *own_records.get(aid, ()),
                *(c.record_ids for c in child_results),
            )
        )

        node_res = ActivityResult(
            activity_id=aid,
            code=act_in.code,
            name=act_in.name,
            parent_id=act_in.parent_id if act_in.parent_id in activities_by_id else None,
            sort_order=act_in.sort_order,
            is_active=act_in.is_active,
            replaced_by=act_in.replaced_by,
            is_leaf=len(child_results) == 0,
            budget=budget_amt,
            budget_per_m2_rzp=budget_per_m2,
            single_unit_rate=single_unit_rate,
            shared_basis_quantity=shared_qty,
            shared_basis_unit=shared_unit,
            committed=committed_amt,
            certified=certified_amt,
            invoiced=invoiced_amt,
            paid=paid_amt,
            unpaid=unpaid_amt,
            advance_outstanding=advance_amt,
            retention=retention_amt,
            estimate=estimate_amt,
            forecast=forecast_amt,
            forecast_per_m2_rzp=forecast_per_m2,
            remaining_work=remaining_amt,
            cash_still_to_pay=cash_amt,
            variance=variance_amt,
            saving=saving_amt,
            overrun=overrun_amt,
            procurement_saving=proc_saving,
            drawer_overruns=tuple(drawer_overruns),
            budget_lines=act_lines,
            record_ids=rec_ids,
        )
        results_by_activity[aid] = node_res
        return node_res

    root_ids = tuple(children_by_parent.get(None, ()))
    ordered_results: list[ActivityResult] = []

    def _collect_preorder(aid: uuid.UUID, seen: set[uuid.UUID]) -> None:
        if aid in seen:
            return
        seen.add(aid)
        ordered_results.append(results_by_activity[aid])
        for cid in children_by_parent.get(aid, ()):
            _collect_preorder(cid, seen)

    visiting_guard: set[uuid.UUID] = set()
    for rid in root_ids:
        _compute_node(rid, visiting_guard)
    for aid in activities_by_id:
        if aid not in results_by_activity:
            _compute_node(aid, visiting_guard)

    seen_order: set[uuid.UUID] = set()
    for rid in root_ids:
        _collect_preorder(rid, seen_order)
    for aid in activities_by_id:
        if aid not in seen_order:
            _collect_preorder(aid, seen_order)

    # 6. Project totals (from commitments + estimates + budget + unallocated payments)
    # Computing totals from commitments + estimates ensures commitments with no allocations
    # (e.g. contract-level tracking before split) are never lost from project totals.
    total_committed = sum((c.value for c in commitment_results if c.kind in ("contract", "award")), _ZERO)
    total_certified = sum((c.certified for c in commitment_results), _ZERO)
    total_invoiced = sum((c.invoiced for c in commitment_results), _ZERO)
    activity_paid = sum((c.paid for c in commitment_results), _ZERO)
    total_paid = activity_paid + unallocated_paid
    total_unpaid = sum((c.unpaid for c in commitment_results), _ZERO)
    total_advance = sum((c.advance_outstanding for c in commitment_results), _ZERO)
    total_retention = sum((c.retention for c in commitment_results), _ZERO)
    total_estimate = sum(own_estimate.values(), _ZERO)
    total_forecast = sum((c.forecast for c in commitment_results), _ZERO) + total_estimate
    total_remaining = total_forecast - total_certified
    total_cash_to_pay = sum((c.cash_still_to_pay for c in commitment_results), _ZERO) + total_estimate
    total_variance = budget.budget_total - total_forecast
    total_forecast_per_m2 = (
        total_forecast / effective_rzp if effective_rzp is not None and effective_rzp > _ZERO else None
    )

    unallocated = UnallocatedRowResult(
        paid=unallocated_paid,
        record_ids=RecordIds(payment_ids=tuple(unallocated_payment_ids)),
    )

    totals_records = merge_record_ids(
        (
            budget.record_ids,
            unallocated.record_ids,
            *(c.record_ids for c in commitment_results),
            *(RecordIds(estimate_ids=tuple(e.id for e in ests)) for ests in estimates_by_activity.values()),
        )
    )

    totals = ProjectTotalsResult(
        budget_base_lines=budget.base_lines_total,
        contingency_amount=budget.contingency_amount,
        budget_total=budget.budget_total,
        budget_per_m2_rzp=budget.budget_per_m2_rzp,
        committed=total_committed,
        certified=total_certified,
        invoiced=total_invoiced,
        paid=total_paid,
        activity_paid=activity_paid,
        unallocated_paid=unallocated_paid,
        unpaid=total_unpaid,
        advance_outstanding=total_advance,
        retention=total_retention,
        estimate=total_estimate,
        forecast=total_forecast,
        forecast_per_m2_rzp=total_forecast_per_m2,
        remaining_work=total_remaining,
        cash_still_to_pay=total_cash_to_pay,
        variance=total_variance,
        saving=max(total_variance, _ZERO),
        overrun=max(-total_variance, _ZERO),
        record_ids=totals_records,
    )

    # 7. Actual rates (6.3)
    actual_rates = _compute_actual_rates(
        activities=results_by_activity,
        commitment_results=commitment_results,
        allocations=inputs.allocations,
        estimates_by_activity=estimates_by_activity,
        effective_rzp_area=effective_rzp,
        status_label=rate_status,
    )

    # 8. Monthly cash flow (6.3)
    cash_flow = compute_monthly_cash_flow(
        confirmed_payments=all_counted_payments,
        commitment_results=commitment_results,
        commitments_by_id=commitments_by_id,
        acts_by_commitment=acts_by_commitment,
        invoices_by_commitment=invoices_by_commitment,
        estimates=inputs.estimates,
        project_currency=project_currency,
        total_cash_still_to_pay=total_cash_to_pay,
        start_date=inputs.start_date,
        end_date=inputs.end_date,
        planned_months=inputs.planned_months,
        as_of_date=inputs.as_of_date,
    )

    return ProjectCalculationResult(
        project_id=inputs.project_id,
        currency=project_currency,
        effective_rzp_area=effective_rzp,
        rate_status_label=rate_status,
        budget=budget,
        commitments=tuple(commitment_results),
        superseded_commitment_ids=tuple(sorted(superseded_ids, key=str)),
        activities=results_by_activity,
        activities_ordered=tuple(ordered_results),
        root_activity_ids=root_ids,
        unallocated=unallocated,
        totals=totals,
        actual_rates=actual_rates,
        cash_flow=cash_flow,
        review_flags=tuple(review_flags),
    )


def aggregate_portfolio(
    results: Sequence[ProjectCalculationResult],
    *,
    currency: str = EURO,
) -> PortfolioCalculationResult:
    """Sum project results and monthly cash flows across accessible projects (6.3)."""
    target_ccy = currency.strip().upper()
    actual_by_month: dict[str, Decimal] = defaultdict(lambda: _ZERO)
    planned_due_by_month: dict[str, Decimal] = defaultdict(lambda: _ZERO)
    planned_spread_by_month: dict[str, Decimal] = defaultdict(lambda: _ZERO)
    actual_ids_by_month: dict[str, list[uuid.UUID]] = defaultdict(list)
    planned_recs_by_month: dict[str, list[RecordIds]] = defaultdict(list)

    budget_total = _ZERO
    committed = _ZERO
    certified = _ZERO
    invoiced = _ZERO
    paid = _ZERO
    unpaid = _ZERO
    advance_outstanding = _ZERO
    retention = _ZERO
    forecast = _ZERO
    remaining_work = _ZERO
    cash_still_to_pay = _ZERO
    variance = _ZERO
    unscheduled_planned = _ZERO

    for proj in results:
        t = proj.totals
        budget_total += convert_amount(t.budget_total, proj.currency, target_ccy)
        committed += convert_amount(t.committed, proj.currency, target_ccy)
        certified += convert_amount(t.certified, proj.currency, target_ccy)
        invoiced += convert_amount(t.invoiced, proj.currency, target_ccy)
        paid += convert_amount(t.paid, proj.currency, target_ccy)
        unpaid += convert_amount(t.unpaid, proj.currency, target_ccy)
        advance_outstanding += convert_amount(t.advance_outstanding, proj.currency, target_ccy)
        retention += convert_amount(t.retention, proj.currency, target_ccy)
        forecast += convert_amount(t.forecast, proj.currency, target_ccy)
        remaining_work += convert_amount(t.remaining_work, proj.currency, target_ccy)
        cash_still_to_pay += convert_amount(t.cash_still_to_pay, proj.currency, target_ccy)
        variance += convert_amount(t.variance, proj.currency, target_ccy)
        unscheduled_planned += convert_amount(proj.cash_flow.unscheduled_planned, proj.currency, target_ccy)

        for bucket in proj.cash_flow.months:
            actual_by_month[bucket.month] += convert_amount(bucket.actual, proj.currency, target_ccy)
            planned_due_by_month[bucket.month] += convert_amount(bucket.planned_due_unpaid, proj.currency, target_ccy)
            planned_spread_by_month[bucket.month] += convert_amount(bucket.planned_spread, proj.currency, target_ccy)
            actual_ids_by_month[bucket.month].extend(bucket.actual_payment_ids)
            planned_recs_by_month[bucket.month].append(bucket.planned_record_ids)

    all_months = sorted({*actual_by_month.keys(), *planned_due_by_month.keys(), *planned_spread_by_month.keys()})
    merged_buckets: list[MonthlyCashFlowBucket] = []
    cf_total_actual = _ZERO
    cf_total_planned = _ZERO
    for m in all_months:
        a_amt = actual_by_month.get(m, _ZERO)
        d_amt = planned_due_by_month.get(m, _ZERO)
        s_amt = planned_spread_by_month.get(m, _ZERO)
        p_amt = d_amt + s_amt
        cf_total_actual += a_amt
        cf_total_planned += p_amt
        merged_buckets.append(
            MonthlyCashFlowBucket(
                month=m,
                actual=a_amt,
                planned=p_amt,
                planned_due_unpaid=d_amt,
                planned_spread=s_amt,
                actual_payment_ids=_dedupe_uuids(actual_ids_by_month.get(m, ())),
                planned_record_ids=merge_record_ids(planned_recs_by_month.get(m, ())),
            )
        )

    return PortfolioCalculationResult(
        project_ids=tuple(p.project_id for p in results),
        currency=target_ccy,
        budget_total=budget_total,
        committed=committed,
        certified=certified,
        invoiced=invoiced,
        paid=paid,
        unpaid=unpaid,
        advance_outstanding=advance_outstanding,
        retention=retention,
        forecast=forecast,
        remaining_work=remaining_work,
        cash_still_to_pay=cash_still_to_pay,
        variance=variance,
        cash_flow=CashFlowResult(
            months=tuple(merged_buckets),
            total_actual=cf_total_actual,
            total_planned=cf_total_planned,
            unscheduled_planned=unscheduled_planned,
        ),
    )


__all__ = [
    "ActInput",
    "ActivityActualRate",
    "ActivityBalanceShare",
    "ActivityInput",
    "ActivityResult",
    "AllocationInput",
    "AreaKindInput",
    "BudgetLineActualRate",
    "BudgetLineInput",
    "BudgetLineResult",
    "BudgetSummaryResult",
    "BudgetVersionInput",
    "CashFlowResult",
    "CommitmentActivityBreakdown",
    "CommitmentInput",
    "CommitmentResult",
    "ContingencyInput",
    "EstimateInput",
    "InvoiceInput",
    "InvoiceSettlementShare",
    "MonthlyCashFlowBucket",
    "OverrunItem",
    "PaymentDerivationError",
    "PaymentInput",
    "PortfolioCalculationResult",
    "ProjectAreaInput",
    "ProjectCalcInput",
    "ProjectCalculationResult",
    "ProjectTotalsResult",
    "RateStatusLabel",
    "RecordIds",
    "ReviewFlag",
    "ReviewFlagCode",
    "SettlementInput",
    "UnallocatedRowResult",
    "VariationInput",
    "aggregate_portfolio",
    "build_opening_position_inputs",
    "calculate_project",
    "compute_budget_summary",
    "compute_commitment",
    "compute_monthly_cash_flow",
    "convert_amount",
    "derive_payment_net_and_vat",
    "distribute_commitment_balances_to_activities",
    "merge_record_ids",
    "round_money",
]
