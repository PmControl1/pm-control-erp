"""A report title that wraps does not print over itself (AUD-046).

The title (18 pt) and section headings (13 pt) inherited the 12 pt leading
of reportlab's Normal style, so a title on two lines put its second line
inside the first.
"""

from __future__ import annotations

from app.modules.reporting.exporters import _export_pdf
from tests.unit.test_pdf_table_cells_stay_in_their_column import drawn_runs

LONG_TITLE = "Месечен отчет за напредъка на строителството, жилищна сграда с подземен паркинг, бул. Витоша"


def test_each_wrapped_title_line_clears_the_one_above() -> None:
    pdf = _export_pdf(
        report_type="executive_summary",
        title=LONG_TITLE,
        project_name="Жилищна сграда",
        currency="EUR",
        generated_at="2026-12-07T10:00:00Z",
        template_data=None,
        data_snapshot={},
        locale="bg",
    )
    title_runs = sorted(
        (run for run in drawn_runs(pdf) if run.size >= 17.5),
        key=lambda run: -run.y,
    )
    assert len(title_runs) >= 2, "the title should wrap onto a second line for this test to mean anything"
    for upper, lower in zip(title_runs, title_runs[1:], strict=False):
        assert upper.y - lower.y >= lower.size, (
            f"title lines {upper.text!r} and {lower.text!r} are {upper.y - lower.y:.1f} pt apart at {lower.size} pt"
        )
