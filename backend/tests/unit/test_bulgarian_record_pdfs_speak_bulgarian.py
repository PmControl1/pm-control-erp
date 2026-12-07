"""Purchase orders, goods receipts, invoices and payments print in Bulgarian (AUD-047).

The document_forms block was missing from backend/locales/bg.json, all 143
keys of it, so every one of these PDFs printed English for a Bulgarian firm.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.core.document_forms_i18n import document_form_catalogue, load_document_forms


def _keys(node: Any, prefix: str = "") -> set[str]:
    if not isinstance(node, dict):
        return {prefix}
    out: set[str] = set()
    for key, value in node.items():
        out |= _keys(value, f"{prefix}.{key}" if prefix else key)
    return out


def test_bulgarian_translates_every_document_form_string() -> None:
    english, bulgarian = load_document_forms("en"), load_document_forms("bg")
    missing = sorted(_keys(english) - _keys(bulgarian))
    assert not missing, f"bg.json is missing {len(missing)} document_forms keys, e.g. {missing[:5]}"


@pytest.mark.parametrize(
    ("form", "key", "expected"),
    [("finance", "invoice_title", "Фактура"), ("procurement", "po_title", "Поръчка за доставка")],
)
def test_a_bulgarian_document_is_bulgarian(form: str, key: str, expected: str) -> None:
    catalogue = document_form_catalogue(form)
    assert "bg" in catalogue.supported
    assert catalogue.normalize("bg-BG") == "bg"
    assert catalogue.tr("bg", key) == expected
    assert catalogue.tr("bg", "footer_page", page=1, total=3) == "Страница 1 от 3"
