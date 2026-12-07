# DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
# Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
"""The readable page of a Factur-X invoice works in Bulgarian (AUD-045).

Asked for ``locale="bg"``, the page fell back to English ("INVOICE", "Net
total") with ISO dates and "22,825.20". And every string the page's Helvetica
cannot draw, Cyrillic among them, went through a Paragraph placed 0.78 of its
size too low: a seller's city overprinted the VAT number under it, and each
line description sat below its own quantity and price. Right-aligned ones were
worse: aligned by the 9999 pt the Paragraph was offered rather than by their
own width, the dates, three column headers and all the total labels were drawn
off the page.

The page is read here the way a person reads it: the text that is on it and
where each piece sits.
"""

from __future__ import annotations

import io
from decimal import Decimal

from pypdf import PdfReader

from app.modules.einvoice import build_einvoice
from app.modules.einvoice.pdf_embed import build_facturx_pdf

# Thousands are grouped with a no-break space, which a PDF text reader hands
# back as an ordinary one.
SP = " "


def _invoice() -> dict:
    return {
        "invoice_number": "0000000142",
        "invoice_direction": "receivable",
        "invoice_date": "2026-11-30",
        "due_date": "2026-12-30",
        "currency_code": "EUR",
        "amount_subtotal": Decimal("48601.08"),
        "tax_amount": Decimal("9720.22"),
        "retention_amount": Decimal("0"),
        "amount_total": Decimal("58321.30"),
        "notes": None,
        "metadata": {
            "einvoice": {
                "vat_rate": "20",
                "buyer_reference": "Договор № 17/2026",
                "payee_iban": "BG80BNBG96611020345678",
                "payee_account_name": "Строймонтаж Пловдив ЕООД",
                "seller": {
                    "name": "Строймонтаж Пловдив ЕООД",
                    "vat_id": "BG123456786",
                    "line1": "ул. „Христо Ботев“ 112",
                    "city": "Пловдив",
                    "postcode": "4000",
                    "country_code": "BG",
                },
                "buyer": {
                    "name": "Жилищна сграда Лозенец АД",
                    "line1": "бул. „Черни връх“ 47",
                    "city": "София",
                    "postcode": "1407",
                    "country_code": "BG",
                },
            }
        },
    }


def _lines() -> list[dict]:
    return [
        {
            "description": "Кофраж на фундаменти и стени на сутерена",
            "unit": "м2",
            "quantity": Decimal("1240.5"),
            "unit_rate": Decimal("18.40"),
            "amount": Decimal("22825.20"),
        },
        {
            "description": "Бетон C25/30 с бетон помпа",
            "unit": "м3",
            "quantity": Decimal("186"),
            "unit_rate": Decimal("138.58"),
            "amount": Decimal("25775.88"),
        },
    ]


def _page(locale: str = "bg") -> tuple[str, dict[str, tuple[float, float]]]:
    """The page's text, and where each run of it starts: ``{text: (x, baseline)}``."""
    inv = build_einvoice(invoice=_invoice(), line_items=_lines(), profile="facturx")
    page = PdfReader(io.BytesIO(build_facturx_pdf(inv, locale=locale))).pages[0]
    where: dict[str, tuple[float, float]] = {}

    def visit(text, cm, tm, _font, _size):
        text = text.replace("\u00a0", " ").strip()
        if text:
            # Paragraphs place through the CTM, drawString through the text matrix.
            where.setdefault(text, (round(cm[4] + tm[4], 1), round(cm[5] + tm[5], 1)))

    return page.extract_text(visitor_text=visit).replace("\u00a0", " "), where


def _at(where: dict[str, tuple[float, float]], start: str) -> tuple[float, float]:
    return next(pos for text, pos in where.items() if text.startswith(start))


def test_the_page_speaks_bulgarian_and_writes_numbers_and_dates_the_bulgarian_way() -> None:
    text, _ = _page()

    for label in ("ФАКТУРА", "Доставчик", "Получател", "ИН по ЗДДС: BG123456786", "Данъчна основа", "ДДС"):
        assert label in text, label
    assert "Дата на издаване: 30.11.2026" in text
    assert "Срок за плащане: 30.12.2026" in text
    assert f"22{SP}825,20" in text
    assert f"58{SP}321,30 EUR" in text
    for english in ("INVOICE", "Net total", "Bill to", "2026-11-30", "22,825.20"):
        assert english not in text, english


def test_cyrillic_sits_on_the_line_it_belongs_to() -> None:
    _, where = _page()

    # The description, its quantity and its amount share one baseline.
    desc_x, desc_y = _at(where, "Кофраж")
    assert _at(where, "1240,5")[1] == desc_y
    assert _at(where, f"22{SP}825,20")[1] == desc_y
    # The city keeps its 5 mm line above the VAT number instead of overprinting it.
    city_y = _at(where, "4000 Пловдив")[1]
    vat_y = _at(where, "ИН по ЗДДС")[1]
    assert round(city_y - vat_y, 1) == round(5 * 72 / 25.4, 1)


def test_right_aligned_cyrillic_is_on_the_page_and_ends_at_its_column() -> None:
    _, where = _page()

    page_width = 595.3
    for label in ("Данъчна основа", "Дата на издаване", "Стойност (EUR)", "Ед. цена"):
        x, _y = _at(where, label)
        assert 0 < x < page_width, (label, x)
    # The totals' labels end where the unit-price column ends, as in English.
    net_x = _at(where, "Данъчна основа")[0]
    assert net_x > page_width / 2


def test_a_description_stops_short_of_its_quantity() -> None:
    long_line = dict(_lines()[0], description="Кофраж на фундаменти и стени на сутерена, вкл. демонтаж и почистване")
    inv = build_einvoice(
        invoice=dict(
            _invoice(),
            amount_subtotal=Decimal("22825.20"),
            tax_amount=Decimal("4565.04"),
            amount_total=Decimal("27390.24"),
        ),
        line_items=[long_line],
        profile="facturx",
    )
    text = PdfReader(io.BytesIO(build_facturx_pdf(inv, locale="bg"))).pages[0].extract_text()

    # Clipped before the quantity column: the two never share characters.
    assert "1240,5" in text
    assert "демонтаж1240,5" not in text.replace(" ", "")
