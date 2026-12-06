"""Render a list of plain text lines as a PDF that can hold any script.

Several exports (tender package summary, form submission, field report) used to
hand-write a one-page PDF with the Type1 Courier base font and a latin-1 byte
stream. Courier covers Latin-1 only, so every Cyrillic letter and the euro sign
came out as ``?``, and anything past the first page was cut off.

This module lays the same lines out with reportlab on A4 in the bundled DejaVu
face (see :mod:`app.core.pdf_fonts`): text wraps at the margin and flows onto as
many pages as it needs. The line conventions the callers already use carry the
structure:

* the first line is the document title;
* ``--- Name ---``, ``== Name ==`` and a line of capitals (``WEATHER``) are
  section headings;
* a line that starts with spaces is indented;
* an empty line is vertical space.
"""

from __future__ import annotations

import io
import re
from collections.abc import Iterable
from xml.sax.saxutils import escape

_HEADING_RE = re.compile(r"^(?:-{2,}\s*(?P<a>.+?)\s*-{2,}|={2,}\s*(?P<b>.+?)\s*={2,})$")


def _heading_text(line: str) -> str | None:
    stripped = line.strip()
    match = _HEADING_RE.match(stripped)
    if match:
        return match.group("a") or match.group("b")
    # A short line of capitals with at least one letter, e.g. "WEATHER" or
    # "DELAYS (2.0 hrs)"; the label part decides, the parenthesis may hold digits.
    label = stripped.split("(")[0].strip()
    if 2 <= len(label) <= 40 and label.upper() == label and label.lower() != label:
        return stripped
    return None


def render_lines_pdf(lines: Iterable[str], *, title: str | None = None) -> bytes:
    """Lay ``lines`` out as an A4 PDF in a Unicode font and return its bytes.

    ``title`` sets the document metadata title; it defaults to the first line.
    """
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    from app.core.pdf_fonts import pdf_font, register_pdf_fonts

    register_pdf_fonts()
    body_font = pdf_font("Helvetica")
    bold_font = pdf_font("Helvetica", bold=True)
    body = ParagraphStyle("text-pdf-body", fontName=body_font, fontSize=10, leading=13)
    indented = ParagraphStyle("text-pdf-indent", parent=body, leftIndent=12)
    heading = ParagraphStyle(
        "text-pdf-heading", parent=body, fontName=bold_font, fontSize=11, leading=15, spaceBefore=6
    )
    doc_title = ParagraphStyle("text-pdf-title", parent=body, fontName=bold_font, fontSize=14, leading=18, spaceAfter=4)

    # Callers sometimes embed "\n" inside one entry; treat it as a line break.
    flat: list[str] = []
    for entry in lines:
        flat.extend(str(entry).split("\n"))

    story: list = []
    first = True
    for line in flat:
        if not line.strip():
            if not first:
                story.append(Spacer(1, 4 * mm))
            continue
        if first:
            story.append(Paragraph(escape(line.strip()), doc_title))
            first = False
            continue
        head = _heading_text(line)
        if head is not None:
            story.append(Paragraph(escape(head), heading))
        elif line.startswith(" "):
            story.append(Paragraph(escape(line.strip()), indented))
        else:
            story.append(Paragraph(escape(line), body))
    if not story:
        story.append(Spacer(1, 1))

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=title if title is not None else (flat[0].strip() if flat else ""),
    )
    doc.build(story)
    return buf.getvalue()
