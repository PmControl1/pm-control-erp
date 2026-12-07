"""Bulgarian money is written and read the Bulgarian way (AUD-053).

``format_money`` branched only on ``locale == "de"``, so a Bulgarian amount
came out as "€ 1,234.56" (and so did "de-DE"). ``parse_money`` refused
"1 234,56", and amounts written in leva ("48,60 лв.") were unreadable.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.core.money import format_money, parse_money, read_written_amount

NBSP = " "


@pytest.mark.parametrize("locale", ["bg", "bg-BG", "bg_BG"])
def test_bulgarian_amounts_group_with_spaces_and_a_decimal_comma(locale: str) -> None:
    assert format_money("1234.56", "EUR", locale) == f"1{NBSP}234,56{NBSP}€"
    assert format_money("-1234567.5", "EUR", locale) == f"-1{NBSP}234{NBSP}567,50{NBSP}€"


def test_a_german_tag_is_german_and_english_stays_english() -> None:
    assert format_money("1234.56", "EUR", "de-DE") == "1.234,56 €"
    assert format_money("1234.56", "EUR", "de") == "1.234,56 €"
    assert format_money("1234.56", "EUR", "en") == "€ 1,234.56"


@pytest.mark.parametrize(
    ("written", "stored"),
    [("1 234,56", "1234.56"), ("1.234,56", "1234.56"), ("48,60", "48.6"), ("1234.5", "1234.5"), ("48,60 €", "48.6")],
)
def test_written_amounts_parse(written: str, stored: str) -> None:
    assert Decimal(parse_money(written)) == Decimal(stored)


@pytest.mark.parametrize("written", ["5000-6000", "approx. 5000", "12.34.5"])
def test_text_that_is_not_one_amount_is_refused(written: str) -> None:
    with pytest.raises(ValueError):
        parse_money(written)


@pytest.mark.parametrize("written", ["48,60 лв.", "48,60 лв", "лв 48,60"])
def test_leva_are_read_as_bgn(written: str) -> None:
    amount = read_written_amount(written)
    assert amount.status == "read"
    assert amount.amount == Decimal("48.60")
    assert amount.currency == "BGN"
