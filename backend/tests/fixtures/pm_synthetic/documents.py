"""Deterministic synthetic documents, OCR ground truth, and reused DXF/IFC drawings.

Covers T02 requirements 6, 7, and 8:
- 12 multi-page digital PDFs in Bulgarian (contracts, Act 19s, addendum, meeting
  minutes, supervision report, technical notices, final report);
- 1 mixed PDF whose page 2 is a pure scanned raster image (no text layer)
  containing ``FACADE-731`` and ``17 март 2027 г.``;
- 1 scanned 3-page bundle PDF containing an Act 19, its matching invoice, and a
  Bulgarian payment order displaying the gross amount only;
- 1 bilingual Bulgarian/English invoice PDF with space thousands separators
  (``12 300,00``);
- 1 Bulgarian priced KSS workbook (``.xlsx``, deterministically zipped);
- 1 EN 16931 UBL 2.1 XML e-invoice generated via ``app.modules.einvoice.ubl``;
- 1 PDF with a ruled grid table extractable by ``pdfplumber``;
- 1 RFC 5322 ``.eml`` email with three attachments (deterministic boundary/headers);
- DXF, IFC, and plan PDF cases reusing ``app.core.bulgarian_demo_drawings``;
- Exact ground-truth text for every scanned page for OCR evaluation (8.2).
"""

from __future__ import annotations

import io
import tempfile
from datetime import date
from decimal import Decimal
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Table, TableStyle

from app.core import bulgarian_demo_drawings as bg_drawings
from app.modules.einvoice.cii import EInvoice, EInvoiceLine, Party, TaxSubtotal
from app.modules.einvoice.ubl import build_ubl_xml
from tests.fixtures.pm_synthetic.rng import (
    anchor_date_for_seed,
    anchor_datetime_for_seed,
    deterministic_uuid,
    format_bg_date,
    format_bg_long_date,
    format_bg_number,
    money_str,
    normalize_dxf_text,
    normalize_pdf_bytes,
    normalize_zip_bytes,
    seeded_rng,
    sha256_bytes,
)

_FONTS_DIR = Path(bg_drawings.__file__).resolve().parent / "fonts"
_FONT_REGULAR_PATH = _FONTS_DIR / "DejaVuSans.ttf"
_FONT_BOLD_PATH = _FONTS_DIR / "DejaVuSans-Bold.ttf"

_SCAN_WIDTH_PX = 1240
_SCAN_HEIGHT_PX = 1754


def _register_pdf_fonts() -> tuple[str, str]:
    """Register the repository's bundled DejaVu Sans fonts with ReportLab."""
    registered = set(pdfmetrics.getRegisteredFontNames())
    if "DejaVuSans" not in registered:
        pdfmetrics.registerFont(TTFont("DejaVuSans", str(_FONT_REGULAR_PATH)))
    if "DejaVuSans-Bold" not in registered:
        pdfmetrics.registerFont(TTFont("DejaVuSans-Bold", str(_FONT_BOLD_PATH)))
    return "DejaVuSans", "DejaVuSans-Bold"


def _render_scanned_page_png(
    lines: list[str],
    *,
    seed: int,
    page_tag: str,
) -> bytes:
    """Render ``lines`` onto a clean high-contrast A4 raster image for OCR testing."""
    rng = seeded_rng(seed, "scan", page_tag)
    img = Image.new("RGB", (_SCAN_WIDTH_PX, _SCAN_HEIGHT_PX), color=(250, 250, 248))
    draw = ImageDraw.Draw(img)

    # Subtle deterministic scan frame and sparse micro-specks outside text lines
    # so the page resembles a clean office scan while keeping OCR CER minimal.
    draw.rectangle((48, 48, _SCAN_WIDTH_PX - 48, _SCAN_HEIGHT_PX - 48), outline=(190, 190, 186), width=2)
    for _ in range(180):
        px = rng.randrange(56, _SCAN_WIDTH_PX - 56)
        py = rng.randrange(56, 95)
        tone = rng.randrange(215, 238)
        draw.point((px, py), fill=(tone, tone, tone))

    title_font = ImageFont.truetype(str(_FONT_BOLD_PATH), 34)
    body_font = ImageFont.truetype(str(_FONT_REGULAR_PATH), 26)
    bold_body_font = ImageFont.truetype(str(_FONT_BOLD_PATH), 26)

    y = 115
    for idx, line in enumerate(lines):
        if not line:
            y += 22
            continue
        if idx == 0:
            font = title_font
            step = 54
        elif line.startswith(("ОБЩО", "СУМА", "РЕФЕРЕНЦИЯ", "FACADE-")):
            font = bold_body_font
            step = 42
        else:
            font = body_font
            step = 40
        draw.text((88, y), line, fill=(18, 18, 22), font=font)
        y += step

    buf = io.BytesIO()
    img.save(buf, format="PNG", compress_level=6, optimize=False)
    return buf.getvalue()


def _render_digital_pdf(
    pages: list[dict[str, Any]],
    *,
    title: str,
    author: str = "PM Control Synthetic Generator",
) -> bytes:
    """Render a multi-page digital PDF (optionally mixing raster scanned pages) with ``invariant=1``."""
    regular, bold = _register_pdf_fonts()
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, invariant=1)
    c.setTitle(title)
    c.setAuthor(author)
    width, height = A4

    for page_index, page in enumerate(pages, start=1):
        if page["kind"] == "scanned":
            img_reader = ImageReader(io.BytesIO(page["png_bytes"]))
            c.drawImage(img_reader, 0, 0, width=width, height=height, preserveAspectRatio=True)
            c.showPage()
            continue

        # Digital text page
        c.setFont(bold, 13)
        c.setFillColor(colors.HexColor("#102030"))
        c.drawString(48, height - 56, page["heading"])
        c.setStrokeColor(colors.HexColor("#4A6075"))
        c.setLineWidth(0.8)
        c.line(48, height - 64, width - 48, height - 64)

        y = height - 88
        c.setFillColor(colors.black)
        for line in page["lines"]:
            if not line:
                y -= 11
                continue
            if line.startswith("## "):
                c.setFont(bold, 10.5)
                c.drawString(48, y, line[3:])
                y -= 17
            else:
                c.setFont(regular, 9.5)
                c.drawString(48, y, line)
                y -= 15

        c.setFont(regular, 8)
        c.setFillColor(colors.HexColor("#555555"))
        c.drawString(48, 30, f"Синтетичен документ (R1) · {title}")
        c.drawRightString(width - 48, 30, f"Стр. {page_index} / {len(pages)}")
        c.showPage()

    c.save()
    return buf.getvalue()


def _render_ruled_table_pdf(
    *,
    title: str,
    subtitle: str,
    headers: list[str],
    rows: list[list[str]],
) -> bytes:
    """Render a single-page PDF containing a strictly ruled grid table for ``pdfplumber`` extraction."""
    regular, bold = _register_pdf_fonts()
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, invariant=1)
    c.setTitle(title)
    c.setAuthor("PM Control Synthetic Generator")
    width, height = A4

    c.setFont(bold, 13)
    c.drawString(36, height - 50, title)
    c.setFont(regular, 9.5)
    c.drawString(36, height - 68, subtitle)

    table_data = [headers, *rows]
    col_widths = [48, 175, 76, 76, 76, 72]
    table = Table(table_data, colWidths=col_widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, 0), bold),
                ("FONTNAME", (0, 1), (-1, -2), regular),
                ("FONTNAME", (0, -1), (-1, -1), bold),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E6EEF5")),
                ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F4F6F8")),
                ("GRID", (0, 0), (-1, -1), 0.75, colors.black),
                ("ALIGN", (0, 0), (0, -1), "CENTER"),
                ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    _, table_h = table.wrapOn(c, width - 72, height - 140)
    table.drawOn(c, 36, height - 96 - table_h)

    c.setFont(regular, 8)
    c.setFillColor(colors.HexColor("#555555"))
    c.drawString(36, 30, "Синтетична таблица с очертани граници за извличане на таблични данни.")
    c.showPage()
    c.save()
    return buf.getvalue()


def _build_kss_xlsx(
    *,
    seed: int,
    project: dict[str, Any],
    issue_date: date,
) -> tuple[bytes, dict[str, Any]]:
    """Build a deterministic Bulgarian KSS ``.xlsx`` workbook with exact numeric totals."""
    wb = Workbook()
    meta_dt = anchor_datetime_for_seed(seed)
    wb.properties.creator = "PM Control Synthetic Generator"
    wb.properties.lastModifiedBy = "PM Control Synthetic Generator"
    wb.properties.created = meta_dt
    wb.properties.modified = meta_dt
    wb.properties.title = f"КСС — {project['name_bg']}"

    ws = wb.active
    assert ws is not None
    ws.title = "КСС"

    ws["A1"] = f"КОЛИЧЕСТВЕНО-СТОЙНОСТНА СМЕТКА (КСС) — {project['name_bg']}"
    ws["A1"].font = Font(name="DejaVu Sans", size=12, bold=True)
    ws["A2"] = f"Обект: {project['code']} · Валута: EUR · Дата: {format_bg_date(issue_date)}"
    ws["A2"].font = Font(name="DejaVu Sans", size=10)

    headers = ["№", "Код", "Описание на вида работа", "Мярка", "Количество", "Ед. цена (EUR)", "Обща стойност (EUR)"]
    header_fill = PatternFill(start_color="D9E6F2", end_color="D9E6F2", fill_type="solid")
    for col_idx, text in enumerate(headers, start=1):
        cell = ws.cell(row=4, column=col_idx, value=text)
        cell.font = Font(name="DejaVu Sans", size=10, bold=True)
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center" if col_idx in (1, 2, 4) else "left")

    sections: list[tuple[str, str, list[tuple[str, str, str, Decimal, Decimal]]]] = [
        (
            "02.1",
            "Част 02.1 Подземна част",
            [
                ("02.1.01", "Масов изкоп с багер и извоз на земни маси", "м³", Decimal("4800.00"), Decimal("14.50")),
                ("02.1.02", "Укрепителна шлицова стена дебелина 60 cm", "м²", Decimal("1250.00"), Decimal("165.00")),
                ("02.1.03", "Подложен бетон C12/15, дебелина 10 cm", "м³", Decimal("320.00"), Decimal("112.00")),
                (
                    "02.1.04",
                    "Фундаментна плоча бетон C30/37 с армировка B500B",
                    "м³",
                    Decimal("1420.00"),
                    Decimal("245.00"),
                ),
            ],
        ),
        (
            "02.2",
            "Част 02.2 Надземна конструкция",
            [
                ("02.2.01", "Стоманобетонови колони и шайби C30/37", "м³", Decimal("980.00"), Decimal("275.00")),
                ("02.2.02", "Етажни стоманобетонови плочи C25/30", "м³", Decimal("2150.00"), Decimal("230.00")),
                ("02.2.03", "Зидария от керамични блокове 25 cm", "м²", Decimal("3400.00"), Decimal("46.00")),
                ("02.2.04", "Стоманобетонови стълбищни рамена и площадки", "м³", Decimal("165.00"), Decimal("290.00")),
            ],
        ),
        (
            "03.2",
            "Част 03.2 ОВК инсталации",
            [
                (
                    "03.2.01",
                    "Доставка и монтаж на въздухоохлаждаем чилър 420 kW",
                    "бр.",
                    Decimal("2.00"),
                    Decimal("68500.00"),
                ),
                ("03.2.02", "Климатични камери с рекуперация 82%", "бр.", Decimal("4.00"), Decimal("29000.00")),
                (
                    "03.2.03",
                    "Въздуховодна мрежа от поцинкована ламарина с изолация",
                    "м²",
                    Decimal("3600.00"),
                    Decimal("42.50"),
                ),
                (
                    "03.2.04",
                    "Струйна вентилация на подземен гараж с CO датчици",
                    "компл.",
                    Decimal("1.00"),
                    Decimal("58400.00"),
                ),
            ],
        ),
        (
            "04.1",
            "Част 04.1 Фасада и топлоизолация",
            [
                (
                    "04.1.01",
                    "Вентилируема фасада с алуминиеви композитни панели A2",
                    "м²",
                    Decimal("2850.00"),
                    Decimal("148.00"),
                ),
                (
                    "04.1.02",
                    "Минерална вата 140 mm (λ=0,034 W/mK) с ветрозащитна мембрана",
                    "м²",
                    Decimal("2850.00"),
                    Decimal("36.00"),
                ),
                (
                    "04.1.03",
                    "Алуминиева окачена фасада с троен стъклопакет Ug=0,6",
                    "м²",
                    Decimal("1920.00"),
                    Decimal("310.00"),
                ),
                ("04.1.04", "Топлоизолация и обшивка по покривни бордове", "м", Decimal("410.00"), Decimal("74.00")),
            ],
        ),
    ]

    row_cursor = 5
    seq = 1
    expected_rows: list[dict[str, Any]] = []
    expected_sections: list[dict[str, Any]] = []
    grand_total = Decimal("0.00")

    section_fill = PatternFill(start_color="EEF2F6", end_color="EEF2F6", fill_type="solid")
    for act_code, sec_title, items in sections:
        ws.cell(row=row_cursor, column=2, value=act_code).font = Font(name="DejaVu Sans", size=10, bold=True)
        sec_cell = ws.cell(row=row_cursor, column=3, value=sec_title)
        sec_cell.font = Font(name="DejaVu Sans", size=10, bold=True)
        for c_i in range(1, 8):
            ws.cell(row=row_cursor, column=c_i).fill = section_fill
        row_cursor += 1

        sec_total = Decimal("0.00")
        for item_code, desc, unit, qty, rate in items:
            line_total = (qty * rate).quantize(Decimal("0.01"))
            sec_total += line_total
            grand_total += line_total
            ws.cell(row=row_cursor, column=1, value=seq)
            ws.cell(row=row_cursor, column=2, value=item_code)
            ws.cell(row=row_cursor, column=3, value=desc)
            ws.cell(row=row_cursor, column=4, value=unit)
            ws.cell(row=row_cursor, column=5, value=float(qty))
            ws.cell(row=row_cursor, column=6, value=float(rate))
            ws.cell(row=row_cursor, column=7, value=float(line_total))
            expected_rows.append(
                {
                    "seq": seq,
                    "activity_code": act_code,
                    "item_code": item_code,
                    "description_bg": desc,
                    "unit": unit,
                    "quantity": money_str(qty),
                    "unit_rate": money_str(rate),
                    "line_total": money_str(line_total),
                }
            )
            seq += 1
            row_cursor += 1

        ws.cell(row=row_cursor, column=3, value=f"Междинна сума {sec_title}").font = Font(
            name="DejaVu Sans", size=9.5, bold=True
        )
        ws.cell(row=row_cursor, column=7, value=float(sec_total)).font = Font(name="DejaVu Sans", size=9.5, bold=True)
        expected_sections.append(
            {
                "activity_code": act_code,
                "title_bg": sec_title,
                "subtotal": money_str(sec_total),
            }
        )
        row_cursor += 1

    ws.cell(row=row_cursor, column=3, value="ОБЩА СТОЙНОСТ БЕЗ ДДС (EUR)").font = Font(
        name="DejaVu Sans", size=10.5, bold=True
    )
    ws.cell(row=row_cursor, column=7, value=float(grand_total)).font = Font(name="DejaVu Sans", size=10.5, bold=True)

    raw_buf = io.BytesIO()
    wb.save(raw_buf)
    xlsx_bytes = normalize_zip_bytes(
        raw_buf.getvalue(),
        core_xml_timestamp_iso=meta_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
    )

    expected_meta = {
        "sheet_name": "КСС",
        "currency": "EUR",
        "row_count": len(expected_rows),
        "sections": expected_sections,
        "rows": expected_rows,
        "grand_total_net": money_str(grand_total),
    }
    return xlsx_bytes, expected_meta


def _build_small_attachment_xlsx(seed: int, issue_date: date) -> bytes:
    """Build a small deterministic ``.xlsx`` KSS appendix for the ``.eml`` transmittal."""
    wb = Workbook()
    meta_dt = anchor_datetime_for_seed(seed)
    wb.properties.creator = "PM Control Synthetic Generator"
    wb.properties.lastModifiedBy = "PM Control Synthetic Generator"
    wb.properties.created = meta_dt
    wb.properties.modified = meta_dt
    ws = wb.active
    assert ws is not None
    ws.title = "Приложение"
    ws.append(["Код", "Описание", "Мярка", "Количество", "Ед. цена (EUR)", "Сума (EUR)"])
    ws.append(["03.3.01", "Полипропиленови тръби PN20 DN40", "м", 420.0, 14.5, 6090.0])
    ws.append(["03.3.02", "Спринклерна помпа с табло 45 m3/h", "бр.", 1.0, 8410.0, 8410.0])
    ws.append(["", f"Общо към {format_bg_date(issue_date)}", "", "", "", 14500.0])
    buf = io.BytesIO()
    wb.save(buf)
    return normalize_zip_bytes(
        buf.getvalue(),
        core_xml_timestamp_iso=meta_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
    )


def _build_xml_einvoice(
    *,
    seller: dict[str, Any],
    buyer: dict[str, Any],
    issue_date: date,
    due_date: date,
) -> tuple[bytes, dict[str, Any]]:
    """Build a strict EN 16931 UBL 2.1 XML e-invoice reusing ``app.modules.einvoice.ubl``."""
    lines = [
        EInvoiceLine(
            line_id="1",
            name="Стоманена армировка B500B диаметър 16 mm",
            quantity=Decimal("12.00"),
            unit="t",
            net_unit_price=Decimal("920.00"),
            line_net_amount=Decimal("11040.00"),
            vat_rate=Decimal("20"),
            vat_category="S",
        ),
        EInvoiceLine(
            line_id="2",
            name="Хидроизолационна битумна мембрана 4,2 mm",
            quantity=Decimal("450.00"),
            unit="m2",
            net_unit_price=Decimal("11.20"),
            line_net_amount=Decimal("5040.00"),
            vat_rate=Decimal("20"),
            vat_category="S",
        ),
        EInvoiceLine(
            line_id="3",
            name="Транспорт и разтоварване на строителен обект",
            quantity=Decimal("1.00"),
            unit="ls",
            net_unit_price=Decimal("920.00"),
            line_net_amount=Decimal("920.00"),
            vat_rate=Decimal("20"),
            vat_category="S",
        ),
    ]
    net_total = Decimal("17000.00")
    vat_total = Decimal("3400.00")
    gross_total = Decimal("20400.00")

    inv = EInvoice(
        profile="ubl",
        invoice_number="0000000812",
        issue_date=issue_date.isoformat(),
        due_date=due_date.isoformat(),
        currency="EUR",
        seller=Party(
            name=seller["name_bg"],
            country_code="BG",
            vat_id=seller["vat_id"],
            legal_id=seller["eik"],
            line1=seller["address"]["street"],
            city=seller["address"]["city"],
            postcode=seller["address"]["postcode"],
            contact_name=seller["contact_name"],
            contact_phone=seller["contact_phone"],
            contact_email=seller["contact_email"],
        ),
        buyer=Party(
            name=buyer["name_bg"],
            country_code="BG",
            vat_id=buyer["vat_id"],
            legal_id=buyer["eik"],
            line1=buyer["address"]["street"],
            city=buyer["address"]["city"],
            postcode=buyer["address"]["postcode"],
        ),
        lines=lines,
        tax_subtotals=[TaxSubtotal(category="S", rate=Decimal("20"), basis=net_total, tax_amount=vat_total)],
        line_total=net_total,
        tax_basis_total=net_total,
        tax_total=vat_total,
        grand_total=gross_total,
        due_payable=gross_total,
        buyer_reference="PRJ-SYN-01 / Д-2027-001",
        payment_terms="Плащане по банков път в срок от 30 календарни дни.",
        payment_means_code="30",
        payee_iban=seller["iban"],
        payee_bic=seller["bic"],
        payee_account_name=seller["name_bg"],
    )
    raw_xml = build_ubl_xml(inv, strict=True).rstrip(b"\n")
    if not raw_xml.startswith(b"<?xml"):
        raw_xml = b'<?xml version="1.0" encoding="UTF-8"?>\n' + raw_xml
    xml_bytes = raw_xml + b"\n"
    expected_meta = {
        "syntax": "UBL 2.1 (EN 16931)",
        "invoice_number": inv.invoice_number,
        "issue_date": inv.issue_date,
        "due_date": inv.due_date,
        "currency": "EUR",
        "seller_name": seller["name_bg"],
        "seller_eik": seller["eik"],
        "seller_vat_id": seller["vat_id"],
        "buyer_name": buyer["name_bg"],
        "buyer_eik": buyer["eik"],
        "buyer_vat_id": buyer["vat_id"],
        "net_amount": money_str(net_total),
        "vat_amount": money_str(vat_total),
        "gross_amount": money_str(gross_total),
        "line_count": len(lines),
        "buyer_reference": inv.buyer_reference,
    }
    return xml_bytes, expected_meta


def _build_transmittal_eml(
    *,
    seed: int,
    sender: dict[str, Any],
    recipient: dict[str, Any],
    project: dict[str, Any],
    issue_date: date,
) -> tuple[bytes, dict[str, Any]]:
    """Build a deterministic ``.eml`` message with exactly three attachments."""
    att1_bytes = _render_digital_pdf(
        [
            {
                "kind": "digital",
                "heading": "ФАКТУРА № 0000000519 (ПРИЛОЖЕНИЕ КЪМ ИМЕЙЛ)",
                "lines": [
                    f"Дата на издаване: {format_bg_date(issue_date)}",
                    f"Обект: {project['code']} — {project['name_bg']}",
                    "Дейност: 03.3 ВиК и пожарогасене",
                    f"Доставчик: {sender['name_bg']} · ЕИК {sender['eik']} · ДДС {sender['vat_id']}",
                    f"Получател: {recipient['name_bg']} · ЕИК {recipient['eik']} · ДДС {recipient['vat_id']}",
                    "",
                    "Описание: Спринклерна помпа и полипропиленови щрангове — етап 1",
                    "Данъчна основа: 14 500,00 EUR",
                    "ДДС 20%: 2 900,00 EUR",
                    "Общо с ДДС: 17 400,00 EUR",
                ],
            }
        ],
        title="Фактура 0000000519",
    )
    att2_bytes = _render_digital_pdf(
        [
            {
                "kind": "digital",
                "heading": "ПРИЕМО-ПРЕДАВАТЕЛЕН ПРОТОКОЛ № ПП-2027-019",
                "lines": [
                    f"Дата: {format_bg_date(issue_date)}",
                    f"Обект: {project['code']} — {project['name_bg']}",
                    "Дейност: 03.3 ВиК и пожарогасене",
                    f"Предал: {sender['name_bg']} (ЕИК {sender['eik']})",
                    f"Приел: {recipient['name_bg']} (ЕИК {recipient['eik']})",
                    "",
                    "Предадено оборудване: Спринклерна помпа с табло 45 m3/h (сериен номер SPR-2027-88).",
                    "Изпитателно налягане на водопроводните щрангове: 10,0 bar за 60 минути — без течове.",
                ],
            }
        ],
        title="Приемо-предавателен протокол ПП-2027-019",
    )
    att3_bytes = _build_small_attachment_xlsx(seed, issue_date)

    msg = EmailMessage()
    msg["From"] = f"{sender['contact_name']} <{sender['contact_email']}>"
    msg["To"] = f"{recipient['contact_name']} <{recipient['contact_email']}>"
    msg["Subject"] = f"[{project['code']}] Фактура 0000000519, протокол и КСС приложение — 03.3 ВиК"
    msg["Date"] = "Mon, 15 Mar 2027 09:30:00 +0200"
    msg["Message-ID"] = f"<{deterministic_uuid(seed, 'eml', 'transmittal')}@synthetic-pm.example>"

    body_text = (
        f"Здравейте,\n\n"
        f"Изпращаме комплект от три документа за обект {project['code']} ({project['name_bg']}), "
        f"дейност 03.3 ВиК и пожарогасене:\n"
        f"1. Фактура № 0000000519 на стойност 14 500,00 EUR без ДДС (17 400,00 EUR с ДДС);\n"
        f"2. Приемо-предавателен протокол ПП-2027-019 за спринклерна помпа SPR-2027-88;\n"
        f"3. Количествено-стойностна таблица (kss_prilojenie.xlsx).\n\n"
        f"С уважение,\n{sender['contact_name']}\n{sender['name_bg']} (ЕИК {sender['eik']})\n"
    )
    msg.set_content(body_text, charset="utf-8")

    attachments_spec = [
        ("faktura_0000000519.pdf", "application", "pdf", att1_bytes),
        ("protokol_pp_2027_019.pdf", "application", "pdf", att2_bytes),
        (
            "kss_prilojenie.xlsx",
            "application",
            "vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            att3_bytes,
        ),
    ]
    for filename, maintype, subtype, payload in attachments_spec:
        msg.add_attachment(payload, maintype=maintype, subtype=subtype, filename=filename)

    boundary = f"===PM-SYNTHETIC-{deterministic_uuid(seed, 'eml', 'boundary').replace('-', '')[:20]}==="
    msg.set_boundary(boundary)
    raw_eml = msg.as_bytes().replace(b"\r\n", b"\n")

    expected_meta = {
        "subject": str(msg["Subject"]),
        "from_email": sender["contact_email"],
        "to_email": recipient["contact_email"],
        "message_id": str(msg["Message-ID"]),
        "attachment_count": len(attachments_spec),
        "attachments": [
            {
                "filename": fname,
                "content_type": f"{mt}/{st}",
                "size_bytes": len(data),
                "sha256": sha256_bytes(data),
            }
            for fname, mt, st, data in attachments_spec
        ],
    }
    return raw_eml, expected_meta


def _generate_reused_drawings(
    *,
    seed: int,
    output_dir: Path,
    draw_date: date,
) -> list[dict[str, Any]]:
    """Reuse ``app.core.bulgarian_demo_drawings`` for DXF, IFC, and plan PDF fixtures."""
    drawings_dir = output_dir / "drawings"
    drawings_dir.mkdir(parents=True, exist_ok=True)

    # 1. DXF via bulgarian_demo_drawings.write_plan_dxf + deterministic header normalization
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_dxf = Path(tmp_dir) / "plan.dxf"
        bg_drawings.write_plan_dxf(tmp_dxf, draw_date)
        normalized_dxf = normalize_dxf_text(tmp_dxf.read_text(encoding="utf-8"), seed=seed)
    dxf_rel = "drawings/A-101_block_a_typical_floor.dxf"
    dxf_bytes = normalized_dxf.encode("utf-8")
    (output_dir / dxf_rel).write_bytes(dxf_bytes)

    # 2. IFC via bulgarian_demo_drawings.model_elements + write_block_ifc
    elements = bg_drawings.model_elements(f"PM-SYN-{seed}")
    ifc_text = bg_drawings.write_block_ifc(elements, draw_date)
    ifc_rel = "drawings/block_a_model.ifc"
    ifc_bytes = ifc_text.replace("\r\n", "\n").encode("utf-8")
    (output_dir / ifc_rel).write_bytes(ifc_bytes)

    # 3. Companion A3 plan PDF via bulgarian_demo_drawings.render_plan_pdf
    raw_plan_pdf = bg_drawings.render_plan_pdf(draw_date)
    plan_pdf_bytes = normalize_pdf_bytes(raw_plan_pdf, seed_tag=f"plan_pdf:{seed}")
    pdf_rel = "drawings/A-101_block_a_typical_floor.pdf"
    (output_dir / pdf_rel).write_bytes(plan_pdf_bytes)

    # Compute exact deterministic quantities directly from bulgarian_demo_drawings geometry.
    room_areas = {r.key: money_str(r.area) for r in bg_drawings.ROOMS}
    window_count_floor = sum(1 for o in bg_drawings.OPENINGS if o.kind == "window")
    door_count_floor = sum(1 for o in bg_drawings.OPENINGS if o.kind != "window")
    ifc_window_count = sum(1 for e in elements if e.ifc_type == "IFCWINDOW")
    ifc_door_count = sum(1 for e in elements if e.ifc_type == "IFCDOOR")
    ifc_wall_count = sum(1 for e in elements if e.ifc_type == "IFCWALL")
    ifc_slab_count = sum(1 for e in elements if e.ifc_type == "IFCSLAB")
    slab_total_volume = sum(Decimal(str(e.quantities["Volume"])) for e in elements if e.ifc_type == "IFCSLAB")

    return [
        {
            "id": deterministic_uuid(seed, "doc", "DRW-DXF-01"),
            "doc_code": "DRW-DXF-01",
            "file_relpath": dxf_rel,
            "mime_type": "image/vnd.dxf",
            "document_type": "drawing_dxf",
            "project_code": "PRJ-SYN-01",
            "activity_code": "01.1",
            "contragent_key": "designer_zeta",
            "page_count": 1,
            "size_bytes": len(dxf_bytes),
            "sha256": sha256_bytes(dxf_bytes),
            "reused_source": "backend/app/core/bulgarian_demo_drawings.py:write_plan_dxf",
            "expected_extraction": {
                "drawing_number": "А-101",
                "width_m": str(bg_drawings.WIDTH),
                "depth_m": str(bg_drawings.DEPTH),
                "layer_count": len(bg_drawings.DXF_LAYERS),
                "layers": sorted(bg_drawings.DXF_LAYERS.keys()),
                "wall_count": len(bg_drawings.WALLS),
                "window_count_per_floor": window_count_floor,
                "door_count_per_floor": door_count_floor,
                "room_areas_m2": room_areas,
            },
        },
        {
            "id": deterministic_uuid(seed, "doc", "DRW-IFC-01"),
            "doc_code": "DRW-IFC-01",
            "file_relpath": ifc_rel,
            "mime_type": "application/x-step",
            "document_type": "bim_ifc",
            "project_code": "PRJ-SYN-01",
            "activity_code": "02.2",
            "contragent_key": "designer_zeta",
            "page_count": 1,
            "size_bytes": len(ifc_bytes),
            "sha256": sha256_bytes(ifc_bytes),
            "reused_source": "backend/app/core/bulgarian_demo_drawings.py:write_block_ifc",
            "expected_extraction": {
                "schema": "IFC2X3",
                "storeys": bg_drawings.STOREYS,
                "total_elements": len(elements),
                "ifc_slab_count": ifc_slab_count,
                "ifc_wall_count": ifc_wall_count,
                "ifc_window_count": ifc_window_count,
                "ifc_door_count": ifc_door_count,
                "slab_total_volume_m3": money_str(slab_total_volume),
            },
        },
        {
            "id": deterministic_uuid(seed, "doc", "DRW-PDF-01"),
            "doc_code": "DRW-PDF-01",
            "file_relpath": pdf_rel,
            "mime_type": "application/pdf",
            "document_type": "drawing_pdf",
            "project_code": "PRJ-SYN-01",
            "activity_code": "01.1",
            "contragent_key": "designer_zeta",
            "page_count": 1,
            "size_bytes": len(plan_pdf_bytes),
            "sha256": sha256_bytes(plan_pdf_bytes),
            "reused_source": "backend/app/core/bulgarian_demo_drawings.py:render_plan_pdf",
            "expected_extraction": {
                "drawing_number": "А-101",
                "scale": "1:100",
                "room_areas_m2": room_areas,
            },
        },
    ]


def generate_documents_and_drawings(
    *,
    seed: int,
    output_dir: Path,
    projects: list[dict[str, Any]],
    contragents: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Generate all synthetic documents, OCR ground-truth entries, and reused DXF/IFC drawings.

    Returns ``(documents_manifest, ocr_ground_truth_pages)``.
    """
    docs_dir = output_dir / "documents"
    docs_dir.mkdir(parents=True, exist_ok=True)

    anchor = anchor_date_for_seed(seed)
    c_by_key = {c["key"]: c for c in contragents}
    p_by_code = {p["code"]: p for p in projects}

    investor = c_by_key["investor_alpha"]
    beta = c_by_key["contractor_beta"]
    gamma = c_by_key["contractor_gamma"]
    delta = c_by_key["contractor_delta"]
    epsilon = c_by_key["contractor_epsilon"]
    zeta = c_by_key["designer_zeta"]
    theta = c_by_key["supervisor_theta"]
    kappa = c_by_key["supplier_kappa"]
    lam = c_by_key["contractor_lambda"]
    omega = c_by_key["supplier_omega"]

    prj1 = p_by_code["PRJ-SYN-01"]
    prj2 = p_by_code["PRJ-SYN-02"]
    prj3 = p_by_code["PRJ-SYN-03"]

    documents_manifest: list[dict[str, Any]] = []
    ocr_ground_truth: list[dict[str, Any]] = []

    def _record_digital_doc(
        *,
        doc_code: str,
        filename: str,
        title: str,
        document_type: str,
        project_code: str,
        activity_code: str,
        contragent_key: str,
        pages: list[dict[str, Any]],
        expected_extraction: dict[str, Any],
    ) -> None:
        pdf_bytes = _render_digital_pdf(pages, title=title)
        rel = f"documents/{filename}"
        (output_dir / rel).write_bytes(pdf_bytes)
        documents_manifest.append(
            {
                "id": deterministic_uuid(seed, "doc", doc_code),
                "doc_code": doc_code,
                "file_relpath": rel,
                "mime_type": "application/pdf",
                "document_type": document_type,
                "project_code": project_code,
                "activity_code": activity_code,
                "contragent_key": contragent_key,
                "contragent_eik": c_by_key[contragent_key]["eik"],
                "page_count": len(pages),
                "has_scanned_pages": any(p["kind"] == "scanned" for p in pages),
                "scanned_pages": [idx for idx, p in enumerate(pages, start=1) if p["kind"] == "scanned"],
                "size_bytes": len(pdf_bytes),
                "sha256": sha256_bytes(pdf_bytes),
                "expected_extraction": expected_extraction,
            }
        )

    # ── 12 Digital Bulgarian Multi-Page PDFs ─────────────────────────────
    _record_digital_doc(
        doc_code="DOC-01",
        filename="01_dogovor_konstrukcia_k1.pdf",
        title="Договор № Д-2027-001 — Надземна конструкция",
        document_type="contract",
        project_code="PRJ-SYN-01",
        activity_code="02.2",
        contragent_key="contractor_beta",
        pages=[
            {
                "kind": "digital",
                "heading": "ДОГОВОР ЗА СТРОИТЕЛСТВО № Д-2027-001",
                "lines": [
                    f"Дата на сключване: {format_bg_date(date(anchor.year, 1, 22))}",
                    f"Обект: {prj1['code']} — {prj1['name_bg']}, {prj1['address']}",
                    "Дейност по каталог: 02.2 Надземна конструкция",
                    f"Възложител: {investor['name_bg']}, ЕИК {investor['eik']}, ДДС {investor['vat_id']}",
                    f"Изпълнител: {beta['name_bg']}, ЕИК {beta['eik']}, ДДС {beta['vat_id']}",
                    "",
                    "## Чл. 1. Предмет и обща договорна стойност",
                    "Изпълнителят се задължава да изпълни грубия строеж на надземната конструкция.",
                    "Обща договорна цена без ДДС: 1 480 000,00 EUR (един милион четиристотин и осемдесет хиляди евро).",
                    "Режим на сертифициране: Акт обр. 19 (кумулативни протоколи).",
                    "Клас на бетона за плочи: C25/30; клас на бетона за колони и шайби: C30/37; армировка: B500B.",
                ],
            },
            {
                "kind": "digital",
                "heading": "ДОГОВОР № Д-2027-001 — ПЛАЩАНИЯ И ГАРАНЦИИ",
                "lines": [
                    "## Чл. 4. Аванс и междинни плащания",
                    "Авансово плащане: 15% от договорната стойност (222 000,00 EUR без ДДС), удържано пропорционално.",
                    "Срок за плащане след одобрен Протокол обр. 19 и фактура: 30 календарни дни.",
                    "Банкова сметка на Изпълнителя: IBAN " + beta["iban"] + ", BIC " + beta["bic"] + ".",
                    "",
                    "## Чл. 5. Гаранционно задържане",
                    "Гаранционно задържане за добро изпълнение: 5% от стойността на всеки Протокол обр. 19.",
                    "Освобождаване: 50% при подписване на Акт обр. 15 и 50% след изтичане на 24 месеца.",
                ],
            },
            {
                "kind": "digital",
                "heading": "ДОГОВОР № Д-2027-001 — СРОКОВЕ И НЕУСТОЙКИ",
                "lines": [
                    "## Чл. 8. Срокове и междинни етапи",
                    "Начало на работите: 01.02.2027 г. Краен срок за кота било: 30.09.2027 г.",
                    "Междинен етап 1 (плоча над партер): 31.03.2027 г.",
                    "Междинен етап 2 (плоча над етаж 4): 30.06.2027 г.",
                    "",
                    "## Чл. 10. Неустойки за забава",
                    "Неустойка при забава по вина на Изпълнителя: 0,15% на ден върху стойността на договора.",
                    "Максимален размер на неустойката за забава: 10% от общата договорна цена.",
                    "Отговорен технически ръководител: " + beta["contact_name"] + ".",
                ],
            },
        ],
        expected_extraction={
            "contract_number": "Д-2027-001",
            "certification_mode": "acts",
            "contract_value_net": "1480000.00",
            "currency": "EUR",
            "advance_pct": "15.00",
            "retention_pct": "5.00",
            "payment_term_days": 30,
        },
    )

    _record_digital_doc(
        doc_code="DOC-02",
        filename="02_dogovor_ovk_k2.pdf",
        title="Договор № Д-2027-002 — ОВК инсталации",
        document_type="contract",
        project_code="PRJ-SYN-01",
        activity_code="03.2",
        contragent_key="contractor_gamma",
        pages=[
            {
                "kind": "digital",
                "heading": "ДОГОВОР ЗА СМР № Д-2027-002 — ЧАСТ ОВК",
                "lines": [
                    f"Дата на сключване: {format_bg_date(date(anchor.year, 2, 2))}",
                    f"Обект: {prj1['code']} — {prj1['name_bg']}",
                    "Дейност по каталог: 03.2 ОВК",
                    f"Възложител: {investor['name_bg']}, ЕИК {investor['eik']}",
                    f"Изпълнител: {gamma['name_bg']}, ЕИК {gamma['eik']}, ДДС {gamma['vat_id']}",
                    "",
                    "## Чл. 1. Обхват и стойност",
                    "Договорна стойност без ДДС: 640 000,00 EUR.",
                    "Основно оборудване: 2 броя въздухоохлаждаеми чилъри по 420 kW всеки.",
                    "Климатични камери: 4 броя с ротационен рекуператор с ефективност минимум 82%.",
                ],
            },
            {
                "kind": "digital",
                "heading": "ДОГОВОР № Д-2027-002 — ТЕХНИЧЕСКИ ПАРАМЕТРИ",
                "lines": [
                    "## Чл. 3. Акустика и автоматизация",
                    "Максимално допустимо ниво на шум в офисните помещения: 35 dBA.",
                    "Интеграция към системата за сградна автоматизация (BMS) по протокол BACnet IP.",
                    "Вентилация на подземен гараж: струйни вентилатори с датчици за въглероден оксид (CO).",
                    "Изпитвания и пусково-наладъчни дейности: непрекъснат 14-дневен тест под товар.",
                ],
            },
            {
                "kind": "digital",
                "heading": "ДОГОВОР № Д-2027-002 — ТЪРГОВСКИ УСЛОВИЯ",
                "lines": [
                    "## Чл. 6. Аванс, гаранция и срокове",
                    "Авансово плащане: 20% (128 000,00 EUR без ДДС) срещу банкова гаранция.",
                    "Гаранционно задържане: 5% от всеки одобрен Протокол обр. 19.",
                    "Срок за завършване и пуск: 15.11.2027 г.",
                    "Гаранционен срок за доставеното ОВК оборудване: 36 месеца от Акт обр. 16.",
                ],
            },
        ],
        expected_extraction={
            "contract_number": "Д-2027-002",
            "certification_mode": "acts",
            "contract_value_net": "640000.00",
            "currency": "EUR",
            "advance_pct": "20.00",
            "retention_pct": "5.00",
        },
    )

    _record_digital_doc(
        doc_code="DOC-03",
        filename="03_dogovor_proektirane_k3.pdf",
        title="Договор № Д-2027-003 — Проектиране",
        document_type="contract",
        project_code="PRJ-SYN-01",
        activity_code="01.1",
        contragent_key="designer_zeta",
        pages=[
            {
                "kind": "digital",
                "heading": "ДОГОВОР ЗА ПРОЕКТИРАНЕ № Д-2027-003",
                "lines": [
                    f"Дата: {format_bg_date(date(anchor.year, 1, 18))}",
                    f"Обект: {prj1['code']} — {prj1['name_bg']}",
                    "Дейност по каталог: 01.1 Архитектурен и конструктивен проект",
                    f"Изпълнител (Проектант): {zeta['name_bg']}, ЕИК {zeta['eik']}, ДДС {zeta['vat_id']}",
                    "",
                    "## Чл. 1. Възнаграждение и етапи",
                    "Обща стойност на проектантския договор без ДДС: 266 400,00 EUR.",
                    "Режим на сертифициране: по фактури (invoices) за приети проектни фази.",
                    "Разпределение на плащанията: 35% Идеен проект, 45% Технически проект, 20% Работен проект.",
                ],
            },
            {
                "kind": "digital",
                "heading": "ДОГОВОР № Д-2027-003 — BIM И АВТОРСКИ НАДЗОР",
                "lines": [
                    "## Чл. 4. BIM изисквания и застраховка",
                    "Изисквано ниво на детайлност на BIM модела в работен проект: LOD 350 във формат IFC2X3.",
                    "Часова ставка за допълнителен авторски надзор извън обхвата: 85,00 EUR/час без ДДС.",
                    "Минимален лимит на застраховка „Професионална отговорност“ на проектанта: 500 000,00 EUR.",
                    "Водещ проектант част Архитектура: " + zeta["contact_name"] + ".",
                ],
            },
        ],
        expected_extraction={
            "contract_number": "Д-2027-003",
            "certification_mode": "invoices",
            "contract_value_net": "266400.00",
            "currency": "EUR",
        },
    )

    _record_digital_doc(
        doc_code="DOC-04",
        filename="04_akt19_konstrukcia_01.pdf",
        title="Протокол обр. 19 № 01/2027 — Д-2027-001",
        document_type="act19",
        project_code="PRJ-SYN-01",
        activity_code="02.2",
        contragent_key="contractor_beta",
        pages=[
            {
                "kind": "digital",
                "heading": "ПРОТОКОЛ ОБР. 19 № 01/2027 ЗА УСТАНОВЯВАНЕ НА ИЗВЪРШЕНИ СМР",
                "lines": [
                    "Дата на протокола: 28.02.2027 г. · Отчетен период: 01.02.2027 – 28.02.2027",
                    f"Обект: {prj1['code']} — {prj1['name_bg']}",
                    "Към Договор № Д-2027-001 · Дейност: 02.2 Надземна конструкция",
                    f"Изпълнител: {beta['name_bg']}, ЕИК {beta['eik']}",
                    "",
                    "## Изпълнени количества през периода",
                    "1. Бетон C25/30 за плочи: 1 120,00 м³ x 145,00 EUR = 162 400,00 EUR",
                    "2. Кофраж за плочи и греди: 4 350,00 м² x 19,00 EUR = 82 600,00 EUR",
                ],
            },
            {
                "kind": "digital",
                "heading": "ПРОТОКОЛ ОБР. 19 № 01/2027 — ОБОБЩЕНИЕ И ПОДПИСИ",
                "lines": [
                    "Стойност на СМР за периода без ДДС: 245 000,00 EUR",
                    "Кумулативна стойност на СМР от началото на договора: 245 000,00 EUR",
                    "Гаранционно задържане (5%): 12 250,00 EUR",
                    "ДДС 20% върху сумата за периода: 49 000,00 EUR",
                    "Проверил строителен надзор: " + theta["name_bg"] + " (" + theta["contact_name"] + ").",
                ],
            },
        ],
        expected_extraction={
            "act_number": "01/2027",
            "contract_number": "Д-2027-001",
            "period_value_net": "245000.00",
            "cumulative_value_net": "245000.00",
            "retention_held": "12250.00",
        },
    )

    _record_digital_doc(
        doc_code="DOC-05",
        filename="05_akt19_konstrukcia_02.pdf",
        title="Протокол обр. 19 № 02/2027 — Д-2027-001",
        document_type="act19",
        project_code="PRJ-SYN-01",
        activity_code="02.2",
        contragent_key="contractor_beta",
        pages=[
            {
                "kind": "digital",
                "heading": "ПРОТОКОЛ ОБР. 19 № 02/2027 (КУМУЛАТИВЕН)",
                "lines": [
                    "Дата на протокола: 31.03.2027 г. · Отчетен период: 01.03.2027 – 31.03.2027",
                    f"Обект: {prj1['code']} — {prj1['name_bg']}",
                    "Към Договор № Д-2027-001 · Дейност: 02.2 Надземна конструкция",
                    f"Изпълнител: {beta['name_bg']}, ЕИК {beta['eik']}",
                    "",
                    "## Сводка по позиции",
                    "Предишно актувано (Акт № 01/2027): 245 000,00 EUR",
                    "Изпълнено за периода (март 2027): 265 000,00 EUR",
                ],
            },
            {
                "kind": "digital",
                "heading": "ПРОТОКОЛ ОБР. 19 № 02/2027 — УДРЪЖКИ И ДЪЛЖИМО",
                "lines": [
                    "Кумулативна стойност на СМР с натрупване: 510 000,00 EUR",
                    "Удръжка за възстановяване на аванс (15% от периода): 39 750,00 EUR",
                    "Гаранционно задържане за периода (5%): 13 250,00 EUR (кумулативно: 25 500,00 EUR)",
                    "Нетна сума за плащане без ДДС след удръжки: 212 000,00 EUR",
                    "Забележка: Протоколът е окончателно проверен по геодезическо заснемане G-2027-03.",
                ],
            },
        ],
        expected_extraction={
            "act_number": "02/2027",
            "contract_number": "Д-2027-001",
            "period_value_net": "265000.00",
            "cumulative_value_net": "510000.00",
            "advance_recovery": "39750.00",
            "retention_held_cumulative": "25500.00",
        },
    )

    _record_digital_doc(
        doc_code="DOC-06",
        filename="06_aneks_01_konstrukcia.pdf",
        title="Анекс № 01 към Договор № Д-2027-001",
        document_type="variation",
        project_code="PRJ-SYN-01",
        activity_code="02.2",
        contragent_key="contractor_beta",
        pages=[
            {
                "kind": "digital",
                "heading": "ДОПЪЛНИТЕЛНО СПОРАЗУМЕНИЕ (АНЕКС № 01) КЪМ ДОГОВОР Д-2027-001",
                "lines": [
                    "Дата: 05.04.2027 г. · Статус: Одобрен (approved)",
                    f"Обект: {prj1['code']} — {prj1['name_bg']}",
                    f"Изпълнител: {beta['name_bg']}, ЕИК {beta['eik']}",
                    "",
                    "## Основание за промяната",
                    "Увеличаване на дебелината на земетръсните шайби на етажи 1–3 от 25 cm на 30 cm.",
                    "Техническа референция от конструктор: STR-REV-09.",
                ],
            },
            {
                "kind": "digital",
                "heading": "АНЕКС № 01 — ПРОМЯНА НА ЦЕНА И СРОК",
                "lines": [
                    "Стойност на одобрения анекс без ДДС: +68 500,00 EUR.",
                    "Актуализирана обща стойност на Договор Д-2027-001: 1 548 500,00 EUR без ДДС.",
                    "Удължаване на крайния срок за кота било: +12 календарни дни (нов срок: 12.10.2027 г.).",
                ],
            },
        ],
        expected_extraction={
            "variation_code": "АНЕКС-01",
            "contract_number": "Д-2027-001",
            "variation_amount_net": "68500.00",
            "revised_contract_value_net": "1548500.00",
            "approval_status": "approved",
        },
    )

    _record_digital_doc(
        doc_code="DOC-07",
        filename="07_protokol_sreshta_04.pdf",
        title="Протокол от строителна среща № 04",
        document_type="meeting_minutes",
        project_code="PRJ-SYN-01",
        activity_code="02.2",
        contragent_key="supervisor_theta",
        pages=[
            {
                "kind": "digital",
                "heading": "ПРОТОКОЛ ОТ СЕДМИЧНА СТРОИТЕЛНА СРЕЩА № 04",
                "lines": [
                    "Дата на срещата: 11.03.2027 г. · Място: Строителен щаб на обект PRJ-SYN-01",
                    f"Водещ срещата: {theta['contact_name']} ({theta['name_bg']})",
                    "",
                    "## Точка 1. График и механизация",
                    "Кулокран TC-02 подлежи на демонтаж на дата 14.08.2027 г. след завършване на покривната плоча.",
                    "Срок за одобрение на фасадния мок-ъп образец: 25.03.2027 г.",
                ],
            },
            {
                "kind": "digital",
                "heading": "ПРОТОКОЛ ОТ СРЕЩА № 04 — КООРДИНАЦИЯ И BIM",
                "lines": [
                    "## Точка 2. Инсталации и BIM колизии",
                    "Дренажната помпа в сутерена се премества в шахта SH-04 съгласно чертеж ВК-204.",
                    "Отчет по BIM координационен пакет CLASH-2027-04: 17 решени колизии и 3 отворени.",
                    "Огнезащитното уплътнение на електроинсталационните щрангове трябва да покрива клас EI 120.",
                ],
            },
            {
                "kind": "digital",
                "heading": "ПРОТОКОЛ ОТ СРЕЩА № 04 — ЗАДАЧИ И ОТГОВОРНИЦИ",
                "lines": [
                    "## Точка 3. Решения и крайни срокове",
                    "Задача M04-01: Бета Монолит Строй да представи график за кофраж етаж 3 до 18.03.2027 г.",
                    "Задача M04-02: Гама Клима Инженеринг да потвърди доставките на чилърите до 22.03.2027 г.",
                    "Следваща редовна оперативна среща: 18.03.2027 г. от 10:00 ч.",
                ],
            },
        ],
        expected_extraction={"meeting_number": "04", "meeting_date": "2027-03-11"},
    )

    _record_digital_doc(
        doc_code="DOC-08",
        filename="08_nadzoren_doklad_q1.pdf",
        title="Тримесечен доклад на строителния надзор — Q1 2027",
        document_type="supervision_report",
        project_code="PRJ-SYN-01",
        activity_code="02.1",
        contragent_key="supervisor_theta",
        pages=[
            {
                "kind": "digital",
                "heading": "ТРИМЕСЕЧЕН ДОКЛАД НА СТРОИТЕЛНИЯ НАДЗОР — Q1 2027",
                "lines": [
                    f"Изготвил: {theta['name_bg']}, ЕИК {theta['eik']}",
                    f"Обект: {prj1['code']} — {prj1['name_bg']}",
                    "Период: 01.01.2027 – 31.03.2027",
                    "",
                    "## Раздел 1. Контрол на качеството на бетона",
                    "Лабораторен протокол № LAB-2027-088 от 28-дневни пробни кубчета за бетон C25/30.",
                    "Средна измерена якост на натиск: 36,4 MPa (при минимално изискване 30,0 MPa).",
                ],
            },
            {
                "kind": "digital",
                "heading": "НАДЗОРЕН ДОКЛАД Q1 2027 — ХИДРОИЗОЛАЦИЯ И НЕСЪОТВЕТСТВИЯ",
                "lines": [
                    "## Раздел 2. Хидроизолация на подземната част",
                    "Положена двупластова SBS модифицирана битумна мембрана с дебелина 4,2 mm.",
                    "Изпитване на шевовете с вакуумна камбана: 100% преминали без забележки.",
                    "",
                    "## Раздел 3. Протоколи за несъответствие (NCR)",
                    "Протокол NCR-014: недостатъчно бетонно покритие на армировката в колона C-12.",
                    "Коригиращите мерки са изпълнени и NCR-014 е официално затворен на 12.03.2027 г.",
                ],
            },
            {
                "kind": "digital",
                "heading": "НАДЗОРЕН ДОКЛАД Q1 2027 — ЗБУТ",
                "lines": [
                    "## Раздел 4. Безопасност и здраве при работа (ЗБУТ)",
                    "Оценка от тримесечния одит по ЗБУТ: 96% съответствие.",
                    "Трудови злополуки със загуба на работно време през Q1 2027: 0 броя.",
                    "Отчетени отработени човекочасове на обекта за тримесечието: 18 450 ч.",
                ],
            },
        ],
        expected_extraction={"report_period": "Q1 2027", "lab_certificate": "LAB-2027-088"},
    )

    _record_digital_doc(
        doc_code="DOC-09",
        filename="09_dogovor_elektro_prj2.pdf",
        title="Договор № Д-2027-011 — Електроинсталации (PRJ-SYN-02)",
        document_type="contract",
        project_code="PRJ-SYN-02",
        activity_code="03.1",
        contragent_key="contractor_delta",
        pages=[
            {
                "kind": "digital",
                "heading": "ДОГОВОР ЗА СМР № Д-2027-011 — ЕЛЕКТРОИНСТАЛАЦИИ",
                "lines": [
                    f"Дата: {format_bg_date(date(anchor.year, 2, 14))}",
                    f"Обект: {prj2['code']} — {prj2['name_bg']}, {prj2['address']}",
                    "Дейност по каталог: 03.1 Електроинсталации",
                    f"Изпълнител: {delta['name_bg']}, ЕИК {delta['eik']}, ДДС {delta['vat_id']}",
                    "",
                    "## Чл. 1. Договорна цена и силово захранване",
                    "Обща договорна стойност без ДДС: 518 400,00 EUR.",
                    "Доставка и монтаж на сух силов трансформатор с мощност 1 000 kVA.",
                ],
            },
            {
                "kind": "digital",
                "heading": "ДОГОВОР № Д-2027-011 — РЕЗЕРВНО ЗАХРАНВАНЕ И ОСВЕТЛЕНИЕ",
                "lines": [
                    "## Чл. 3. Дизелов генератор и осветление",
                    "Авариен дизелов генератор с мощност 250 kVA и горивен резервоар за 12 часа автономност.",
                    "LED осветителни тела с минимална светлинна ефективност 135 lm/W и управление DALI-2.",
                    "Изисквано максимално преходно съпротивление на заземителната уредба: 2,0 Ohm.",
                ],
            },
            {
                "kind": "digital",
                "heading": "ДОГОВОР № Д-2027-011 — ПЛАЩАНЕ И СРОК",
                "lines": [
                    "## Чл. 6. Условия за плащане",
                    "Срок за плащане на фактури след одобрен Протокол обр. 19: 45 календарни дни.",
                    "Гаранционно задържане: 5% от актуваните суми.",
                    "Краен срок за електроизмервания и пуск: 20.12.2027 г.",
                ],
            },
        ],
        expected_extraction={
            "contract_number": "Д-2027-011",
            "certification_mode": "acts",
            "contract_value_net": "518400.00",
            "payment_term_days": 45,
        },
    )

    _record_digital_doc(
        doc_code="DOC-10",
        filename="10_dogovor_dostavka_asansiori_prj2.pdf",
        title="Договор за доставка № Д-2027-012 — Асансьори (PRJ-SYN-02)",
        document_type="contract",
        project_code="PRJ-SYN-02",
        activity_code="03.4",
        contragent_key="supplier_omega",
        pages=[
            {
                "kind": "digital",
                "heading": "ДОГОВОР ЗА ДОСТАВКА И МОНТАЖ № Д-2027-012",
                "lines": [
                    f"Дата: {format_bg_date(date(anchor.year, 2, 20))}",
                    f"Обект: {prj2['code']} — {prj2['name_bg']}",
                    "Дейност по каталог: 03.4 Асансьорни уредби",
                    f"Доставчик: {omega['name_bg']}, ЕИК {omega['eik']}, ДДС {omega['vat_id']}",
                    "",
                    "## Чл. 1. Оборудване и стойност",
                    "Обща стойност без ДДС: 208 000,00 EUR (4 броя x 52 000,00 EUR).",
                    "Режим на сертифициране: по фактури (invoices) при доставка и монтаж.",
                    "Технически характеристики: безредукторни MRL асансьори, товароподемност 1 000 kg / 13 лица.",
                ],
            },
            {
                "kind": "digital",
                "heading": "ДОГОВОР № Д-2027-012 — ПАРАМЕТРИ И СРОКОВЕ",
                "lines": [
                    "Номинална скорост на движение: 1,6 m/s · Брой спирки: 7 спирки.",
                    "Минимална светла височина на последната спирка (шахтова глава): 3 600 mm.",
                    "Производствен срок за доставка след одобрение на работните чертежи: 18 седмици.",
                    "Пълна заводска гаранция след въвеждане в експлоатация: 36 месеца.",
                ],
            },
        ],
        expected_extraction={
            "contract_number": "Д-2027-012",
            "certification_mode": "invoices",
            "contract_value_net": "208000.00",
        },
    )

    _record_digital_doc(
        doc_code="DOC-11",
        filename="11_pismo_fasada_promiana_prj2.pdf",
        title="Уведомление № УВ-2027-019 — Фасадни панели (PRJ-SYN-02)",
        document_type="correspondence",
        project_code="PRJ-SYN-02",
        activity_code="04.1",
        contragent_key="contractor_epsilon",
        pages=[
            {
                "kind": "digital",
                "heading": "ОФИЦИАЛНО УВЕДОМЛЕНИЕ № УВ-2027-019 ЗА ПРОМЯНА НА СПЕЦИФИКАЦИЯ",
                "lines": [
                    "Дата: 19.03.2027 г.",
                    f"От: {epsilon['name_bg']}, ЕИК {epsilon['eik']}",
                    f"До: {investor['name_bg']} · Копие: {theta['name_bg']}",
                    f"Обект: {prj2['code']} — {prj2['name_bg']} · Дейност: 04.1 Вентилируема фасада",
                    "",
                    "## Предложение за техническо подобрение",
                    "Увеличаване на дебелината на каменната минерална вата от 120 mm на 140 mm (λ = 0,034 W/mK).",
                    "Алуминиеви композитни панели с клас по реакция на огън A2-s1,d0.",
                ],
            },
            {
                "kind": "digital",
                "heading": "УВЕДОМЛЕНИЕ № УВ-2027-019 — СТОЙНОСТ И СРОК",
                "lines": [
                    "Коефициент на топлопреминаване на остъкляването: троен стъклопакет Ug = 0,6 W/m2K.",
                    "Индикативна стойност на предложената промяна без ДДС: +24 800,00 EUR.",
                    "Срок за доставка на панелите след писмено потвърждение: 6 седмици.",
                    "Статус на искането: чака одобрение от Възложителя (pending variation).",
                ],
            },
        ],
        expected_extraction={
            "notice_number": "УВ-2027-019",
            "requested_variation_net": "24800.00",
        },
    )

    _record_digital_doc(
        doc_code="DOC-12",
        filename="12_okonchatelen_otchet_prj3.pdf",
        title="Окончателен отчет — PRJ-SYN-03 Морски Хоризонт",
        document_type="final_report",
        project_code="PRJ-SYN-03",
        activity_code="01",
        contragent_key="supervisor_theta",
        pages=[
            {
                "kind": "digital",
                "heading": "ОКОНЧАТЕЛЕН ТЕХНИЧЕСКИ И ФИНАНСОВ ОТЧЕТ ЗА ЗАВЪРШЕН ОБЕКТ",
                "lines": [
                    f"Обект: {prj3['code']} — {prj3['name_bg']}, {prj3['address']}",
                    f"Изготвил: {theta['name_bg']}, ЕИК {theta['eik']}",
                    "Статус на обекта: Завършен (окончателни норми — final).",
                    "",
                    "## Площи и окончателни финансови показатели",
                    "Окончателно РЗП с подземни нива: 6 400,00 м².",
                    "Окончателна обща строителна стойност без ДДС: 5 696 000,00 EUR.",
                    "Окончателна цена на квадратен метър РЗП: 890,00 EUR/м² РЗП.",
                ],
            },
            {
                "kind": "digital",
                "heading": "ОКОНЧАТЕЛЕН ОТЧЕТ PRJ-SYN-03 — ВЪВЕЖДАНЕ В ЕКСПЛОАТАЦИЯ",
                "lines": [
                    "## Разрешение за ползване и гаранционни срокове",
                    "Разрешение за ползване (Акт обр. 16) № СТ-05-412, издадено на 20.11.2026 г.",
                    "Гаранционен срок за носещата конструкция: 10 години.",
                    "Гаранционен срок за ОВК, ВиК и електроинсталации: 5 години.",
                    "Срок за гаранционна поддръжка на озеленяването: 24 месеца.",
                ],
            },
        ],
        expected_extraction={
            "act16_number": "СТ-05-412",
            "final_cost_net": "5696000.00",
            "final_per_m2_rzp": "890.00",
        },
    )

    # ── Document 13: PDF whose Page 2 is a scanned image with FACADE-731 and 17 март 2027 г. ──
    doc13_scan_lines = [
        "ПРОТОКОЛ ЗА ОГЛЕД НА ФАСАДНА МОСТРА",
        "РЕФЕРЕНЦИЯ: FACADE-731",
        "Дата на огледа: 17 март 2027 г.",
        "",
        f"Обект: {prj1['code']} — Северна Дъга, София",
        "Дейност: 04.1 Вентилируема фасада и топлоизолация",
        f"Изпълнител: {epsilon['name_bg']}",
        f"ЕИК на изпълнителя: {epsilon['eik']}",
        "",
        "Проверена система: алуминиева подконструкция серия ALU-90.",
        "Топлотехнически коефициент на мострата: U = 0,24 W/m2K.",
        "Изпитване на изтръгване на анкерите: 6,8 kN (изискване 5,0 kN).",
        "Заключение: Мостра FACADE-731 се одобрява за серийно изпълнение.",
    ]
    doc13_page2_png = _render_scanned_page_png(doc13_scan_lines, seed=seed, page_tag="doc13_page2")
    _record_digital_doc(
        doc_code="DOC-13",
        filename="13_facade_inspection_mixed_scan.pdf",
        title="Протокол за фасадна мостра FACADE-731 (смесен PDF)",
        document_type="inspection_protocol",
        project_code="PRJ-SYN-01",
        activity_code="04.1",
        contragent_key="contractor_epsilon",
        pages=[
            {
                "kind": "digital",
                "heading": "ПРИДРУЖИТЕЛНО ПИСМО — ОГЛЕД НА ФАСАДНА МОСТРА",
                "lines": [
                    f"Обект: {prj1['code']} — {prj1['name_bg']}",
                    "Дейност: 04.1 Вентилируема фасада и топлоизолация",
                    f"Подател: {epsilon['name_bg']}, ЕИК {epsilon['eik']}",
                    "",
                    "На страница 2 от настоящия документ е приложен сканираният подписан протокол от огледа.",
                    "На страница 3 е приложен контролният лист за архивно завеждане.",
                ],
            },
            {
                "kind": "scanned",
                "png_bytes": doc13_page2_png,
            },
            {
                "kind": "digital",
                "heading": "КОНТРОЛЕН ЛИСТ ЗА АРХИВИРАНЕ — ФАСАДА",
                "lines": [
                    f"Обект: {prj1['code']} · Дейност: 04.1",
                    "Проверен от строителен надзор: " + theta["name_bg"] + ".",
                    "Забележка: Протоколът на стр. 2 подлежи на OCR индексиране на български и английски език.",
                ],
            },
        ],
        expected_extraction={
            "reference_code": "FACADE-731",
            "inspection_date_bg": "17 март 2027 г.",
            "inspection_date_iso": "2027-03-17",
            "scanned_page": 2,
            "u_value": "0,24 W/m2K",
            "anchor_pullout_kn": "6,8 kN",
        },
    )
    ocr_ground_truth.append(
        {
            "document_id": deterministic_uuid(seed, "doc", "DOC-13"),
            "doc_code": "DOC-13",
            "file_relpath": "documents/13_facade_inspection_mixed_scan.pdf",
            "page": 2,
            "language_hint": "bul+eng",
            "expected_text": "\n".join(doc13_scan_lines),
            "required_tokens": ["FACADE-731", "17 март 2027 г.", epsilon["eik"], "6,8 kN", "0,24 W/m2K"],
        }
    )

    # ── Document 14: Scanned 3-page bundle (Act 19 + Invoice + Gross-only Payment Order) ──
    bundle_act_lines = [
        "ПРОТОКОЛ ОБР. 19 № 03/2027",
        "Дата: 24 март 2027 г.",
        f"Обект: {prj1['code']} — Северна Дъга",
        "Договор: Д-2027-002 · Дейност: 03.2 ОВК",
        f"Изпълнител: {gamma['name_bg']}",
        f"ЕИК: {gamma['eik']}",
        "",
        "Извършени ОВК монтажни работи за периода без ДДС: 18 500,00 EUR",
        "Кумулативна стойност с натрупване от началото: 48 500,00 EUR",
        "Гаранционно задържане (5%): 925,00 EUR",
        "ДДС 20% върху периода: 3 700,00 EUR",
        "ОБЩО ЗА ФАКТУРИРАНЕ С ДДС: 22 200,00 EUR",
    ]
    bundle_inv_lines = [
        "ФАКТУРА № 0000000417",
        "Дата на издаване: 25.03.2027",
        f"Доставчик: {gamma['name_bg']}",
        f"ЕИК: {gamma['eik']} · ДДС №: {gamma['vat_id']}",
        f"Получател: {investor['name_bg']}",
        f"ЕИК: {investor['eik']} · ДДС №: {investor['vat_id']}",
        "",
        "Основание: СМР по Протокол обр. 19 № 03/2027 към Договор Д-2027-002",
        "Данъчна основа (нето): 18 500,00 EUR",
        "ДДС 20%: 3 700,00 EUR",
        "ОБЩО ЗА ПЛАЩАНЕ (БРУТО): 22 200,00 EUR",
    ]
    # Bulgarian bank payment order carries ONLY the gross amount (budget-rules.md 6.1).
    bundle_pay_lines = [
        "ПЛАТЕЖНО НАРЕЖДАНЕ ЗА КРЕДИТЕН ПРЕВОД",
        "Референция на банката: BNK-2027-0417",
        "Дата на вальор: 29.03.2027",
        "",
        f"Наредител: {investor['name_bg']}",
        f"IBAN на наредителя: {investor['iban']}",
        f"Получател: {gamma['name_bg']}",
        f"IBAN на получателя: {gamma['iban']}",
        f"BIC: {gamma['bic']}",
        "",
        "Основание за плащане: Плащане по Фактура 0000000417",
        "СУМА ЗА ПРЕВОД: 22 200,00 EUR",
    ]

    b_p1_png = _render_scanned_page_png(bundle_act_lines, seed=seed, page_tag="doc14_page1_act19")
    b_p2_png = _render_scanned_page_png(bundle_inv_lines, seed=seed, page_tag="doc14_page2_invoice")
    b_p3_png = _render_scanned_page_png(bundle_pay_lines, seed=seed, page_tag="doc14_page3_payment")

    _record_digital_doc(
        doc_code="DOC-14",
        filename="14_scanned_bundle_act19_invoice_payment.pdf",
        title="Сканиран комплект — Акт 19, фактура и платежно нареждане",
        document_type="scanned_bundle",
        project_code="PRJ-SYN-01",
        activity_code="03.2",
        contragent_key="contractor_gamma",
        pages=[
            {"kind": "scanned", "png_bytes": b_p1_png},
            {"kind": "scanned", "png_bytes": b_p2_png},
            {"kind": "scanned", "png_bytes": b_p3_png},
        ],
        expected_extraction={
            "bundle_parts": [
                {
                    "page": 1,
                    "document_type": "act19",
                    "act_number": "03/2027",
                    "contract_number": "Д-2027-002",
                    "period_value_net": "18500.00",
                    "cumulative_value_net": "48500.00",
                    "retention_held": "925.00",
                },
                {
                    "page": 2,
                    "document_type": "invoice",
                    "invoice_number": "0000000417",
                    "seller_eik": gamma["eik"],
                    "net_amount": "18500.00",
                    "vat_amount": "3700.00",
                    "gross_amount": "22200.00",
                },
                {
                    "page": 3,
                    "document_type": "payment_order",
                    "bank_reference": "BNK-2027-0417",
                    "invoice_reference": "0000000417",
                    "gross_amount_only": "22200.00",
                    "derived_net_via_settlement": "18500.00",
                    "derived_vat_via_settlement": "3700.00",
                },
            ]
        },
    )
    for page_no, lines_list, req_tokens in (
        (1, bundle_act_lines, ["ПРОТОКОЛ ОБР. 19 № 03/2027", "18 500,00 EUR", "48 500,00 EUR", "925,00 EUR"]),
        (
            2,
            bundle_inv_lines,
            ["ФАКТУРА № 0000000417", gamma["vat_id"], "18 500,00 EUR", "3 700,00 EUR", "22 200,00 EUR"],
        ),
        (3, bundle_pay_lines, ["ПЛАТЕЖНО НАРЕЖДАНЕ", "BNK-2027-0417", "0000000417", "22 200,00 EUR"]),
    ):
        ocr_ground_truth.append(
            {
                "document_id": deterministic_uuid(seed, "doc", "DOC-14"),
                "doc_code": "DOC-14",
                "file_relpath": "documents/14_scanned_bundle_act19_invoice_payment.pdf",
                "page": page_no,
                "language_hint": "bul+eng",
                "expected_text": "\n".join(lines_list),
                "required_tokens": req_tokens,
            }
        )

    # ── Document 15: Bilingual invoice with space thousands separators (12 300,00) ──
    bilingual_net = Decimal("12300.00")
    bilingual_vat = Decimal("2460.00")
    bilingual_gross = Decimal("14760.00")
    _record_digital_doc(
        doc_code="DOC-15",
        filename="15_bilingual_invoice_12300.pdf",
        title="Двуезична фактура / Bilingual Invoice 0000000623",
        document_type="invoice",
        project_code="PRJ-SYN-02",
        activity_code="03.1",
        contragent_key="contractor_delta",
        pages=[
            {
                "kind": "digital",
                "heading": "ФАКТУРА / INVOICE № 0000000623",
                "lines": [
                    f"Дата на издаване / Issue Date: {format_bg_date(date(anchor.year, 3, 22))}",
                    f"Падеж / Due Date: {format_bg_date(date(anchor.year, 5, 6))}",
                    f"Обект / Project: {prj2['code']} — {prj2['name_bg']} ({prj2['name_en']})",
                    "Договор / Contract: Д-2027-011 · Дейност / Activity: 03.1 Електроинсталации",
                    "",
                    f"Доставчик / Supplier: {delta['name_bg']} ({delta['name_en']})",
                    f"ЕИК / Reg. No.: {delta['eik']} · ДДС № / VAT ID: {delta['vat_id']}",
                    f"Получател / Buyer: {investor['name_bg']} ({investor['name_en']})",
                    f"ЕИК / Reg. No.: {investor['eik']} · ДДС № / VAT ID: {investor['vat_id']}",
                    "",
                    "## Позиции / Line Items",
                    "1. Кабелни скари и силово окабеляване / Cable trays & power cabling: 7 500,00 EUR",
                    "2. Табла главно разпределение / Main distribution panels: 4 800,00 EUR",
                    "",
                    f"Данъчна основа / Net Amount: {format_bg_number(bilingual_net)} EUR",
                    f"ДДС 20% / VAT 20%: {format_bg_number(bilingual_vat)} EUR",
                    f"Общо за плащане / Total Due: {format_bg_number(bilingual_gross)} EUR",
                    f"Банкова сметка / Bank IBAN: {delta['iban']} · BIC: {delta['bic']}",
                ],
            }
        ],
        expected_extraction={
            "invoice_number": "0000000623",
            "bilingual": True,
            "formatted_net_bg": "12 300,00",
            "net_amount": money_str(bilingual_net),
            "vat_amount": money_str(bilingual_vat),
            "gross_amount": money_str(bilingual_gross),
            "currency": "EUR",
            "seller_eik": delta["eik"],
        },
    )

    # ── Document 16: KSS .xlsx ───────────────────────────────────────────
    kss_bytes, kss_expected = _build_kss_xlsx(seed=seed, project=prj1, issue_date=date(anchor.year, 2, 5))
    kss_rel = "documents/16_kss_budget_extract.xlsx"
    (output_dir / kss_rel).write_bytes(kss_bytes)
    documents_manifest.append(
        {
            "id": deterministic_uuid(seed, "doc", "DOC-16"),
            "doc_code": "DOC-16",
            "file_relpath": kss_rel,
            "mime_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "document_type": "kss_xlsx",
            "project_code": "PRJ-SYN-01",
            "activity_code": "02",
            "contragent_key": "designer_zeta",
            "contragent_eik": zeta["eik"],
            "page_count": 1,
            "has_scanned_pages": False,
            "scanned_pages": [],
            "size_bytes": len(kss_bytes),
            "sha256": sha256_bytes(kss_bytes),
            "expected_extraction": kss_expected,
        }
    )

    # ── Document 17: XML E-Invoice (EN 16931 UBL 2.1) ────────────────────
    xml_bytes, xml_expected = _build_xml_einvoice(
        seller=kappa,
        buyer=investor,
        issue_date=date(anchor.year, 3, 18),
        due_date=date(anchor.year, 4, 17),
    )
    xml_rel = "documents/17_einvoice_ubl.xml"
    (output_dir / xml_rel).write_bytes(xml_bytes)
    documents_manifest.append(
        {
            "id": deterministic_uuid(seed, "doc", "DOC-17"),
            "doc_code": "DOC-17",
            "file_relpath": xml_rel,
            "mime_type": "application/xml",
            "document_type": "einvoice_xml",
            "project_code": "PRJ-SYN-01",
            "activity_code": "02.2",
            "contragent_key": "supplier_kappa",
            "contragent_eik": kappa["eik"],
            "page_count": 1,
            "has_scanned_pages": False,
            "scanned_pages": [],
            "size_bytes": len(xml_bytes),
            "sha256": sha256_bytes(xml_bytes),
            "reused_source": "backend/app/modules/einvoice/ubl.py:build_ubl_xml",
            "expected_extraction": xml_expected,
        }
    )

    # ── Document 18: PDF with a ruled table ──────────────────────────────
    table_headers = ["Код", "Дейност", "Бюджет", "Договорено", "Актувано", "Остатък"]
    table_rows = [
        ["01.1", "Проектиране", "266 400,00", "266 400,00", "213 120,00", "53 280,00"],
        ["02.1", "Подземна част", "1 134 250,00", "1 090 000,00", "1 090 000,00", "0,00"],
        ["02.2", "Надземна конструкция", "2 842 000,00", "1 548 500,00", "510 000,00", "1 038 500,00"],
        ["02.3", "Покрив и хидроизолация", "212 800,00", "198 000,00", "0,00", "198 000,00"],
        ["03.1", "Електроинсталации", "799 200,00", "760 000,00", "152 000,00", "608 000,00"],
        ["03.2", "ОВК инсталации", "741 750,00", "640 000,00", "48 500,00", "591 500,00"],
        ["04.1", "Вентилируема фасада", "1 263 210,00", "1 180 000,00", "0,00", "1 180 000,00"],
        ["06.2", "Озеленяване", "105 000,00", "94 000,00", "0,00", "94 000,00"],
        ["ОБЩО", "Всичко (EUR без ДДС)", "7 364 610,00", "5 776 900,00", "2 013 620,00", "3 763 280,00"],
    ]
    ruled_pdf_bytes = _render_ruled_table_pdf(
        title=f"СВОДНА ТАБЛИЦА ЗА ИЗПЪЛНЕНИЕ — {prj1['code']}",
        subtitle=f"Обект: {prj1['name_bg']} · Данни към {format_bg_long_date(date(anchor.year, 3, 31))} · EUR без ДДС",
        headers=table_headers,
        rows=table_rows,
    )
    ruled_rel = "documents/18_ruled_table_schedule.pdf"
    (output_dir / ruled_rel).write_bytes(ruled_pdf_bytes)
    documents_manifest.append(
        {
            "id": deterministic_uuid(seed, "doc", "DOC-18"),
            "doc_code": "DOC-18",
            "file_relpath": ruled_rel,
            "mime_type": "application/pdf",
            "document_type": "ruled_table_pdf",
            "project_code": "PRJ-SYN-01",
            "activity_code": "02",
            "contragent_key": "supervisor_theta",
            "contragent_eik": theta["eik"],
            "page_count": 1,
            "has_scanned_pages": False,
            "scanned_pages": [],
            "size_bytes": len(ruled_pdf_bytes),
            "sha256": sha256_bytes(ruled_pdf_bytes),
            "expected_extraction": {
                "table_headers": table_headers,
                "table_rows": table_rows,
                "row_count": len(table_rows),
            },
        }
    )

    # ── Document 19: .eml with three attachments ─────────────────────────
    eml_bytes, eml_expected = _build_transmittal_eml(
        seed=seed,
        sender=lam,
        recipient=investor,
        project=prj1,
        issue_date=date(anchor.year, 3, 15),
    )
    eml_rel = "documents/19_transmittal_three_attachments.eml"
    (output_dir / eml_rel).write_bytes(eml_bytes)
    documents_manifest.append(
        {
            "id": deterministic_uuid(seed, "doc", "DOC-19"),
            "doc_code": "DOC-19",
            "file_relpath": eml_rel,
            "mime_type": "message/rfc822",
            "document_type": "email_eml",
            "project_code": "PRJ-SYN-01",
            "activity_code": "03.3",
            "contragent_key": "contractor_lambda",
            "contragent_eik": lam["eik"],
            "page_count": 1,
            "has_scanned_pages": False,
            "scanned_pages": [],
            "size_bytes": len(eml_bytes),
            "sha256": sha256_bytes(eml_bytes),
            "expected_extraction": eml_expected,
        }
    )

    # ── Reused DXF, IFC, and Plan PDF Drawings (Item 8) ──────────────────
    drawing_entries = _generate_reused_drawings(
        seed=seed,
        output_dir=output_dir,
        draw_date=date(anchor.year, 1, 25),
    )
    documents_manifest.extend(drawing_entries)

    return documents_manifest, ocr_ground_truth
