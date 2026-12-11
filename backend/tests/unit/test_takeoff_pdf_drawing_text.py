"""A drawing's text survives the table finder.

Walls drawn as filled rectangles make pdfplumber's table finder report tables
whose cells are all empty. The page text used to be built only from those
cells, so a plan with room labels and a title block came back with no text and
was treated as a scan that needs OCR.
"""

from __future__ import annotations

from app.modules.takeoff.pdf_extract_worker import extract_pdf_data


def test_a_plan_with_ruled_walls_keeps_its_text(tmp_path):
    """The complete demo's floor plan: walls as filled boxes, labels between them."""
    from datetime import date

    from app.core.bulgarian_demo_drawings import render_plan_pdf

    pdf = tmp_path / "plan.pdf"
    pdf.write_bytes(render_plan_pdf(date(2026, 12, 10)))
    result = extract_pdf_data(str(pdf), 5, filename="plan.pdf")
    page = result["pages"][0]
    assert page["has_text"] is True
    assert "Блок А" in page["text"] and "98,35 м²" in page["text"]


def test_a_real_table_still_reads_as_its_cells(tmp_path):
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle

    pdf = tmp_path / "table.pdf"
    doc = SimpleDocTemplate(str(pdf), pagesize=A4)
    table = Table([["Item", "Qty"], ["Concrete C25/30", "86.92"], ["Rebar B500B", "4.30"]])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, "black")]))
    doc.build([table])
    page = extract_pdf_data(str(pdf), 5, filename="table.pdf")["pages"][0]
    assert page["tables"] and page["tables"][0][1] == ["Concrete C25/30", "86.92"]
    assert "Concrete C25/30\t86.92" in page["text"]
