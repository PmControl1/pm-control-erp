"""The Bulgarian cover page of a payment request, rendered with ReportLab.

The cover is always exactly one page: an engineer prints it alone to sign, and
the signed scan replaces it page for page. Content that would not fit is
shrunk to fit rather than spilled onto a second page.

It is built only from the frozen record (or, for a preview, from the current
draft), never from anything read on the fly. Signature lines are empty: no
signature, stamp or initials is ever copied onto a new cover. In copy mode and
with test numbers the page carries a diagonal test mark, so it cannot be
mistaken for an official request.
"""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.core.pdf_fonts import pdf_font

DOC_TYPE_LABELS = {
    "invoice": "Фактура",
    "invoice_continuation": "Фактура (продължение)",
    "credit_note": "Кредитно известие",
    "protocol": "Протокол / акт",
    "handwritten_version": "Протокол (коригиран)",
    "settlement_22": "Сметка обр. 22",
    "existing_cover": "Предишна заглавна страница",
    "supporting": "Придружаващ документ",
    "unknown": "Документ",
}

ROLE_LABELS = {"prepared": "Изготвил", "checked": "Проверил", "approved": "Одобрил"}


@dataclass
class CoverAttachment:
    doc_type: str
    file_name: str
    source_page: int
    output_page: int


@dataclass
class CoverData:
    title: str
    number_display: str
    date: str
    project_name: str
    subproject: str
    client_name: str
    client_eik: str
    supplier_name: str
    supplier_eik: str
    invoice_number: str
    invoice_date: str
    service_date: str
    act_numbers: str
    description: str
    budget_article: str
    budget_activity: str
    payment_type: str
    requester: str
    currency: str
    amounts: list[tuple[str, Decimal | None, bool]]
    attachments: list[CoverAttachment]
    approvers: list[dict[str, str]]
    verification_code: str
    footer: str
    test_mark: str = ""
    logo_png: bytes | None = None
    notes: list[str] = field(default_factory=list)


def verification_code(request_id: str, issue_version: int, payable: str, invoice_number: str) -> str:
    """The code printed on a cover and read back from its signed scan."""
    digest = hashlib.sha256(f"{request_id}|{issue_version}|{payable}|{invoice_number}".encode()).hexdigest()
    short = request_id.replace("-", "")[:8].upper()
    return f"ISK-{short}-{issue_version}-{digest[:4].upper()}"


def format_money(value: Decimal | None) -> str:
    """Bulgarian money formatting: ``1 234,56``. Unknown renders as a dash, never as zero."""
    if value is None:
        return "—"
    sign = "-" if value < 0 else ""
    text = f"{abs(value):,.2f}"
    whole, frac = text.split(".")
    return f"{sign}{whole.replace(',', '\u00a0')},{frac}"


def format_date(iso: str) -> str:
    if len(iso) >= 10 and iso[4] == "-" and iso[7] == "-":
        return f"{iso[8:10]}.{iso[5:7]}.{iso[0:4]}"
    return iso


def render_cover(data: CoverData) -> bytes:
    """One A4 page as PDF bytes."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, KeepInFrame, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    body, bold = pdf_font("Helvetica"), pdf_font("Helvetica-Bold")
    base = ParagraphStyle("base", fontName=body, fontSize=9, leading=11.5)
    small = ParagraphStyle("small", parent=base, fontSize=7.5, leading=9.5, textColor=colors.HexColor("#444444"))
    label = ParagraphStyle("label", parent=base, textColor=colors.HexColor("#555555"))
    strong = ParagraphStyle("strong", parent=base, fontName=bold)
    title = ParagraphStyle("title", parent=base, fontName=bold, fontSize=15, leading=19, alignment=TA_CENTER)
    sub = ParagraphStyle("sub", parent=base, alignment=TA_CENTER)
    right = ParagraphStyle("right", parent=base, alignment=TA_RIGHT)
    right_bold = ParagraphStyle("right_bold", parent=right, fontName=bold, fontSize=11, leading=14)

    def p(text: str, style: ParagraphStyle = base) -> Paragraph:
        return Paragraph(_esc(text), style)

    story: list[Any] = []

    head_left: Any = p("")
    if data.logo_png:
        try:
            img = Image(io.BytesIO(data.logo_png))
            ratio = img.imageWidth / max(img.imageHeight, 1)
            img.drawHeight = 16 * mm
            img.drawWidth = min(16 * mm * ratio, 60 * mm)
            head_left = img
        except Exception:  # noqa: BLE001 - a broken logo never blocks the cover
            head_left = p("")
    head = Table([[head_left, p(data.project_name, right_bold)]], colWidths=[70 * mm, 104 * mm])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story += [head, Spacer(1, 4 * mm)]
    story.append(Paragraph(_esc(f"{data.title} № {data.number_display}"), title))
    story.append(p(f"Дата: {format_date(data.date)}", sub))
    story.append(Spacer(1, 4 * mm))

    info_rows = [
        ("Обект", data.project_name),
        ("Подобект", data.subproject),
        ("Възложител", _party(data.client_name, data.client_eik)),
        ("Изпълнител", _party(data.supplier_name, data.supplier_eik)),
        ("Фактура", f"№ {data.invoice_number} от {format_date(data.invoice_date)}" if data.invoice_number else ""),
    ]
    if data.service_date and data.service_date != data.invoice_date:
        info_rows.append(("Дата на данъчно събитие", format_date(data.service_date)))
    info_rows += [
        ("Акт / протокол №", data.act_numbers),
        ("Описание", data.description),
        ("Бюджетна позиция", " — ".join(x for x in (data.budget_article, data.budget_activity) if x)),
        ("Вид плащане", data.payment_type),
        ("Заявител", data.requester),
    ]
    info = Table(
        [[p(k, label), p(v or "—")] for k, v in info_rows],
        colWidths=[42 * mm, 132 * mm],
    )
    info.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#DDDDDD")),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    story += [info, Spacer(1, 4 * mm)]

    amount_rows = []
    total_index = None
    for i, (name, value, is_total) in enumerate(data.amounts):
        style_l, style_r = (strong, right_bold) if is_total else (base, right)
        amount_rows.append([p(name, style_l), p(f"{format_money(value)} {data.currency}", style_r)])
        if is_total:
            total_index = i
    amounts = Table(amount_rows, colWidths=[120 * mm, 54 * mm])
    style = [
        ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#DDDDDD")),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]
    if total_index is not None:
        style += [
            ("BACKGROUND", (0, total_index), (-1, total_index), colors.HexColor("#F1F4F8")),
            ("LINEABOVE", (0, total_index), (-1, total_index), 0.8, colors.black),
        ]
    amounts.setStyle(TableStyle(style))
    story += [amounts, Spacer(1, 4 * mm)]

    if data.attachments:
        story.append(p("Приложения", strong))
        att_rows = [[p("№", small), p("Документ", small), p("Файл, стр.", small), p("Стр. в пакета", small)]]
        for i, a in enumerate(data.attachments, start=1):
            att_rows.append(
                [
                    p(str(i), small),
                    p(DOC_TYPE_LABELS.get(a.doc_type, a.doc_type), small),
                    p(f"{a.file_name}, стр. {a.source_page}", small),
                    p(str(a.output_page), small),
                ]
            )
        att = Table(att_rows, colWidths=[10 * mm, 48 * mm, 92 * mm, 24 * mm], repeatRows=1)
        att.setStyle(
            TableStyle(
                [
                    ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.HexColor("#999999")),
                    ("TOPPADDING", (0, 0), (-1, -1), 1),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                ]
            )
        )
        story += [att, Spacer(1, 4 * mm)]

    for note in data.notes:
        story.append(p(note, small))
    if data.notes:
        story.append(Spacer(1, 3 * mm))

    if data.approvers:
        cells = []
        for a in data.approvers:
            role = ROLE_LABELS.get(a.get("role", ""), a.get("role", ""))
            cells.append(
                [
                    p(role, label),
                    p(a.get("name", "") or "", strong),
                    p(a.get("title", "") or "", small),
                    Spacer(1, 9 * mm),
                    p("Подпис: ____________________", small),
                    p("Дата: ______________", small),
                ]
            )
        width = 174 * mm / max(len(cells), 1)
        approvals = Table([cells], colWidths=[width] * len(cells))
        approvals.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.append(approvals)

    story += [Spacer(1, 4 * mm), p(f"Код за проверка: {data.verification_code}", small), p(data.footer, small)]

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"{data.title} {data.number_display}",
        author="PM Project Management",
    )
    frame_w, frame_h = doc.width, doc.height
    one_page = KeepInFrame(frame_w, frame_h, story, mode="shrink")

    def decorate(canvas: Any, _doc: Any) -> None:
        if not data.test_mark:
            return
        canvas.saveState()
        canvas.setFont(bold, 46)
        canvas.setFillColor(colors.Color(0.85, 0.1, 0.1, alpha=0.12))
        canvas.translate(A4[0] / 2, A4[1] / 2)
        canvas.rotate(35)
        canvas.drawCentredString(0, 0, data.test_mark)
        canvas.restoreState()

    doc.build([one_page], onFirstPage=decorate, onLaterPages=decorate)
    return buffer.getvalue()


def _party(name: str, eik: str) -> str:
    if name and eik:
        return f"{name}, ЕИК {eik}"
    return name or (f"ЕИК {eik}" if eik else "")


def _esc(text: str) -> str:
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
