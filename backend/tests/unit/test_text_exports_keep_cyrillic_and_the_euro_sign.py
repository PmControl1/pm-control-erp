"""The plain-text PDF exports keep Cyrillic, the euro sign and every page.

The field report, form submission and tender summary exports wrote a one-page
Type1 Courier PDF through ``encode("latin-1", "replace")``, so Bulgarian text
came out as ``???`` and anything past the first page was dropped (AUD-010).
They now share :func:`app.core.text_pdf.render_lines_pdf`.
"""

from __future__ import annotations

import io

from pypdf import PdfReader

from app.core.text_pdf import render_lines_pdf
from app.modules.fieldreports.service import _build_minimal_pdf
from app.modules.forms.service import _render_text_pdf

BG = "Кофраж и армиране на плоча — бетон C25/30, 12 м³ по 98,40 €/м³"


def _text(pdf: bytes) -> tuple[str, int]:
    reader = PdfReader(io.BytesIO(pdf))
    return "\n".join(page.extract_text() or "" for page in reader.pages), len(reader.pages)


def test_the_shared_renderer_keeps_cyrillic_and_the_euro_sign() -> None:
    text, _ = _text(render_lines_pdf(["Отчет", "WEATHER", f"  {BG}"]))
    assert "?" not in text
    assert "Кофраж" in text and "€" in text and "м³" in text


def test_a_long_report_flows_onto_more_pages() -> None:
    lines = ["Дневен отчет"] + [f"Ред {i}: {BG}" for i in range(200)]
    text, pages = _text(render_lines_pdf(lines))
    assert pages > 1
    assert "Ред 199" in text


def test_the_field_report_export_keeps_bulgarian_text() -> None:
    text, _ = _text(_build_minimal_pdf(f"PM Project Management\nFIELD REPORT\n\nWORK PERFORMED\n  {BG}"))
    assert "Кофраж" in text and "€" in text


def test_the_form_submission_export_keeps_bulgarian_text() -> None:
    text, _ = _text(_render_text_pdf(["Ежедневна проверка", f"Бележка: {BG}"]))
    assert "Кофраж" in text and "€" in text
