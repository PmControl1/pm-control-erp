"""Money rules of a payment request: Decimal arithmetic, unknown kept apart from zero.

Every amount here is invented for the test.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.modules.iskania.money import (
    Adjustment,
    Amount,
    MoneyInputs,
    RoundingRule,
    compute_totals,
    parse_amount_text,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1 234,56", "1234.56"),
        ("1.234,56", "1234.56"),
        ("1,234.56", "1234.56"),
        ("1234.56", "1234.56"),
        ("12,5", "12.5"),
        ("1.234", "1234"),
        ("1 234 567,00 лв.", "1234567.00"),
        ("€ 2 000,00", "2000.00"),
        ("-150,00", "-150.00"),
        ("150,00-", "-150.00"),
        ("(150.00)", "-150.00"),
        ("0010", "10"),
        ("1\u00a0234,50", "1234.50"),
    ],
)
def test_amounts_are_read_as_written(text: str, expected: str) -> None:
    assert parse_amount_text(text) == Decimal(expected)


@pytest.mark.parametrize("text", ["", "abc", "1,2,3", "12.34.5", "—", "1.2345", None])
def test_anything_unreadable_is_none_never_zero(text: str | None) -> None:
    assert parse_amount_text(text) is None  # type: ignore[arg-type]


def test_standard_case_tax_base_from_work_after_discount_less_advance() -> None:
    totals = compute_totals(
        MoneyInputs(
            work_gross=Amount.known("12500.00"),
            discount=Amount.known("500.00"),
            work_amount=Amount.unknown(),
            advance_applied=Amount.known("2000.00"),
            retention=Amount.known("600.00"),
            printed_tax_base=Amount.known("10000.00"),
            printed_vat=Amount.known("2000.00"),
            printed_gross=Amount.known("12000.00"),
        )
    )
    assert totals.work_amount.value == Decimal("12000.00")
    assert totals.tax_base.value == Decimal("10000.00")
    assert totals.vat_amount.value == Decimal("2000.00")
    assert totals.invoice_gross.value == Decimal("12000.00")
    assert totals.payable.value == Decimal("11400.00")
    assert totals.blocking == []


def test_unknown_advance_makes_every_dependent_total_unknown() -> None:
    totals = compute_totals(MoneyInputs(work_amount=Amount.known("1000"), advance_applied=Amount.unknown()))
    assert totals.tax_base.is_unknown
    assert totals.vat_amount.is_unknown
    assert totals.payable.is_unknown
    assert any(f.code == "unknown_value" and f.field == "advance_applied" for f in totals.blocking)


def test_absent_advance_counts_as_zero() -> None:
    totals = compute_totals(MoneyInputs(work_amount=Amount.known("1000"), advance_applied=Amount.absent()))
    assert totals.tax_base.value == Decimal("1000.00")
    assert totals.payable.value == Decimal("1200.00")


def test_retention_is_deducted_once_and_a_guarantee_is_not_a_discount() -> None:
    # A guarantee withheld from the payment, distinct from a discount on the
    # work and from the advance: each appears exactly once.
    totals = compute_totals(
        MoneyInputs(
            work_gross=Amount.known("20000.00"),
            discount=Amount.known("1000.00"),
            advance_applied=Amount.known("3000.00"),
            retention=Amount.known("800.00"),
        )
    )
    assert totals.tax_base.value == Decimal("16000.00")
    assert totals.invoice_gross.value == Decimal("19200.00")
    assert totals.payable.value == Decimal("18400.00")


def test_printed_gross_that_already_lacks_the_retention_is_flagged() -> None:
    totals = compute_totals(
        MoneyInputs(
            work_amount=Amount.known("10000"),
            retention=Amount.known("500"),
            printed_gross=Amount.known("11500"),
        )
    )
    codes = {f.code for f in totals.blocking}
    assert "retention_already_deducted" in codes
    assert "printed_mismatch" in codes


def test_discount_already_taken_shows_as_inconsistency() -> None:
    totals = compute_totals(
        MoneyInputs(
            work_gross=Amount.known("10000"),
            discount=Amount.known("1000"),
            work_amount=Amount.known("8000"),
        )
    )
    assert any(f.code == "discount_inconsistent" for f in totals.blocking)


def test_vat_rounding_inside_tolerance_agrees() -> None:
    totals = compute_totals(MoneyInputs(work_amount=Amount.known("1000.03"), printed_vat=Amount.known("200.00")))
    assert totals.vat_amount.value == Decimal("200.01")
    assert not any(f.code == "printed_mismatch" for f in totals.findings)


def test_vat_difference_beyond_tolerance_blocks() -> None:
    totals = compute_totals(MoneyInputs(work_amount=Amount.known("1000.00"), printed_vat=Amount.known("199.00")))
    assert any(f.code == "printed_mismatch" and f.field == "vat_amount" for f in totals.blocking)


def test_nonstandard_vat_rate_routes_to_manual_review() -> None:
    totals = compute_totals(MoneyInputs(work_amount=Amount.known("100"), vat_rate=Decimal("9")))
    assert any(f.code == "vat_rate_nonstandard" for f in totals.blocking)


def test_advance_larger_than_work_blocks() -> None:
    totals = compute_totals(MoneyInputs(work_amount=Amount.known("100"), advance_applied=Amount.known("150")))
    assert any(f.code == "advance_exceeds_work" for f in totals.blocking)


def test_signed_adjustments_and_project_rounding() -> None:
    totals = compute_totals(
        MoneyInputs(
            work_amount=Amount.known("1000"),
            adjustments=[Adjustment("bonus", Decimal("50")), Adjustment("penalty", Decimal("-120.004"))],
        ),
        RoundingRule(places=2),
    )
    assert totals.adjustments_total == Decimal("-70.00")
    assert totals.payable.value == Decimal("1130.00")


def test_amount_json_round_trip_keeps_the_three_states_apart() -> None:
    for amount in (Amount.known("0"), Amount.absent(), Amount.unknown(), Amount.known("12.30")):
        assert Amount.from_json(amount.to_json()) == amount
    assert Amount.from_json({"state": "known", "value": "x"}).is_unknown
    assert Amount.from_json(None).is_unknown
