"""The Bulgarian interim acceptance protocol (акт обр. 19) for a progress claim.

In Bulgaria an interim payment is certified on the quantities of the priced
bill (КСС) with a protocol for the works carried out, the form the trade calls
"акт обр. 19": one row per bill item with its quantity, unit price and value
under the contract, what was done in the period and what has been done since
the start, then the totals, the VAT and the signatures of the employer, the
contractor and the site supervisor (AUD-050). The claim's figures already hold
all of it; this module lays them out.

:func:`build_act19` turns plain objects into the print model, so it can be
tested without a database, and :func:`render_act19_pdf` draws it in landscape
A4. Only the lines a claim moved, in this period or before it, are listed: the
protocol records work done, not the whole bill. A claim billed off recorded
cost, with no lines behind its gross, prints one row for the contract.

Numbers are written the Bulgarian way (``1 234,56``) and dates as
``dd.mm.yyyy``. A party the contract does not name gets a blank line to fill
in by hand, because a printed protocol is signed on paper.
"""

from __future__ import annotations

import io
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from xml.sax.saxutils import escape

ZERO = Decimal("0")
CENT = Decimal("0.01")
NBSP = " "
BLANK = "." * 60

# Roles on a contract's party list, as the protocol names them.
EMPLOYER_ROLES = ("employer",)
CONTRACTOR_ROLES = ("contractor",)
SUPERVISOR_ROLES = ("consultant", "engineer", "architect")


@dataclass(frozen=True)
class Act19Row:
    number: str
    code: str
    description: str
    unit: str
    contract_qty: Decimal | None
    unit_rate: Decimal | None
    contract_value: Decimal | None
    period_qty: Decimal | None
    period_value: Decimal
    cumulative_qty: Decimal | None
    cumulative_value: Decimal
    section: str = ""


@dataclass(frozen=True)
class Act19:
    claim_number: str
    claim_date: str
    period_from: str
    period_to: str
    project_name: str
    site: str
    contract_code: str
    contract_title: str
    employer: str
    contractor: str
    supervisor: str
    currency: str
    rows: list[Act19Row] = field(default_factory=list)
    contract_value: Decimal = ZERO
    contract_total: Decimal = ZERO
    period_total: Decimal = ZERO
    cumulative_total: Decimal = ZERO
    vat_rate: Decimal | None = None
    vat_amount: Decimal | None = None
    period_total_with_vat: Decimal | None = None
    retention: Decimal = ZERO


def _dec(value: Any) -> Decimal:
    try:
        number = Decimal(str(value if value is not None else 0))
    except (InvalidOperation, ValueError):
        return ZERO
    return number if number.is_finite() else ZERO


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def bg_number(value: Decimal | None, places: int = 2) -> str:
    """``1234.5`` as ``1 234,50`` (no-break space between thousands)."""
    if value is None:
        return ""
    quantum = Decimal(1).scaleb(-places)
    text = f"{value.quantize(quantum, rounding=ROUND_HALF_UP):,.{places}f}"
    return text.replace(",", NBSP).replace(".", ",")


def bg_quantity(value: Decimal | None) -> str:
    """A quantity with as many decimals as it carries, up to three."""
    if value is None:
        return ""
    exponent = value.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP).normalize().as_tuple().exponent
    places = min(3, max(0, -exponent)) if isinstance(exponent, int) else 0
    return bg_number(value, places)


def bg_date(value: Any) -> str:
    """An ISO date or datetime as ``dd.mm.yyyy``; anything else as written."""
    if value is None or value == "":
        return ""
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y")
    if isinstance(value, date):
        return value.strftime("%d.%m.%Y")
    text = str(value).strip()
    try:
        return date.fromisoformat(text[:10]).strftime("%d.%m.%Y")
    except ValueError:
        return text


def _party(parties: Iterable[Any], roles: tuple[str, ...]) -> str:
    named = [p for p in parties if (getattr(p, "party_role", "") or "") in roles and getattr(p, "display_name", "")]
    named.sort(key=lambda p: (not bool(getattr(p, "is_primary", False)), roles.index(p.party_role)))
    return str(named[0].display_name) if named else ""


def _site(project: Any) -> str:
    address = getattr(project, "address", None)
    if isinstance(address, Mapping):
        parts = [str(address.get(key) or "").strip() for key in ("street", "postal_code", "city") if address.get(key)]
        return ", ".join(p for p in parts if p)
    return str(address or "").strip()


def build_act19(
    *,
    claim: Any,
    contract: Any,
    project: Any,
    contract_lines: list[Any],
    claim_lines: list[Any],
    prior_qty_by_line: Mapping[Any, Decimal],
    prior_value_by_line: Mapping[Any, Decimal],
    parties: list[Any],
    vat_rate: Decimal | None,
    own_company: str = "",
) -> Act19:
    """The print model of one claim's protocol.

    ``prior_*_by_line`` are what the claims before this one recorded per
    contract line (quantity and value). ``own_company`` names this
    installation's company, which is the contractor on a contract with a
    client and the employer on a subcontract, when the party list does not
    name that side.
    """
    by_line = {cl.contract_line_id: cl for cl in claim_lines}
    rows: list[Act19Row] = []
    ordered = sorted(contract_lines, key=lambda line: (getattr(line, "order_index", 0) or 0, str(line.code or "")))
    for line in ordered:
        claim_line = by_line.get(line.id)
        period_qty = _dec(getattr(claim_line, "period_completed_qty", 0)) if claim_line else ZERO
        period_value = _dec(getattr(claim_line, "period_completed_value", 0)) if claim_line else ZERO
        prior_qty = _dec(prior_qty_by_line.get(line.id, ZERO))
        prior_value = _dec(prior_value_by_line.get(line.id, ZERO))
        if not (period_qty or period_value or prior_qty or prior_value):
            continue
        # Prior claims plus this one, the same way the quantity is counted, so
        # the two columns since the start always describe the same work. (The
        # stored cumulative value is whatever the line was saved with and can
        # be 0 on a line written without it.)
        cumulative_value = prior_value + period_value
        rows.append(
            Act19Row(
                number=str(len(rows) + 1),
                code=str(line.code or ""),
                description=str(line.description or ""),
                unit=str(line.unit or ""),
                contract_qty=_dec(line.quantity),
                unit_rate=_dec(line.unit_rate),
                contract_value=_dec(line.total_value),
                period_qty=period_qty,
                period_value=_money(period_value),
                cumulative_qty=prior_qty + period_qty,
                cumulative_value=_money(cumulative_value),
                section=str(getattr(line, "scope_section", "") or ""),
            )
        )

    contract_value = _money(_dec(getattr(contract, "total_value", 0)))
    if not rows and _dec(getattr(claim, "gross_amount", 0)):
        # Billed off recorded cost: no schedule line carries the money.
        gross = _money(_dec(claim.gross_amount))
        prior = _money(sum((_dec(v) for v in prior_value_by_line.values()), ZERO))
        rows.append(
            Act19Row(
                number="1",
                code=str(contract.code or ""),
                description=str(contract.title or ""),
                unit="",
                contract_qty=None,
                unit_rate=None,
                contract_value=contract_value,
                period_qty=None,
                period_value=gross,
                cumulative_qty=None,
                cumulative_value=prior + gross,
            )
        )

    # The table's own total: the contract value of the items it lists. The
    # whole contract's value is printed in the header.
    contract_total = _money(sum((r.contract_value or ZERO for r in rows), ZERO))
    period_total = _money(sum((r.period_value for r in rows), ZERO))
    cumulative_total = _money(sum((r.cumulative_value for r in rows), ZERO))
    vat_amount = _money(period_total * vat_rate / Decimal(100)) if vat_rate is not None else None

    we_are_contractor = (getattr(contract, "counterparty_type", "client") or "client") == "client"
    employer = _party(parties, EMPLOYER_ROLES) or ("" if we_are_contractor else own_company)
    contractor = _party(parties, CONTRACTOR_ROLES) or (own_company if we_are_contractor else "")

    return Act19(
        claim_number=str(getattr(claim, "claim_number", "") or ""),
        claim_date=bg_date(getattr(claim, "application_date", None) or getattr(claim, "claim_date", None)),
        period_from=bg_date(getattr(claim, "period_from", None) or getattr(claim, "period_start", None)),
        period_to=bg_date(getattr(claim, "period_to", None) or getattr(claim, "period_end", None)),
        project_name=str(getattr(project, "name", "") or ""),
        site=_site(project),
        contract_code=str(getattr(contract, "code", "") or ""),
        contract_title=str(getattr(contract, "title", "") or ""),
        employer=employer,
        contractor=contractor,
        supervisor=_party(parties, SUPERVISOR_ROLES),
        currency=str(getattr(claim, "currency", "") or getattr(contract, "currency", "") or ""),
        rows=rows,
        contract_value=contract_value,
        contract_total=contract_total,
        period_total=period_total,
        cumulative_total=cumulative_total,
        vat_rate=vat_rate,
        vat_amount=vat_amount,
        period_total_with_vat=(period_total + vat_amount) if vat_amount is not None else None,
        retention=_money(_dec(getattr(claim, "retention_amount", 0))),
    )


def file_name(act: Act19) -> str:
    number = "".join(c for c in act.claim_number if c.isalnum() or c in "-_") or "claim"
    return f"Akt19_{number}.pdf"


# ── PDF ─────────────────────────────────────────────────────────────────────

_HEADERS = (
    "№",
    "Шифър",
    "Наименование на СМР",
    "Мярка",
    "Количество по договор",
    "Единична цена",
    "Стойност по договор",
    "Количество за периода",
    "Стойност за периода",
    "Количество от началото",
    "Стойност от началото",
)


def render_act19_pdf(act: Act19) -> bytes:
    """The protocol as landscape A4: header, the works table, totals, signatures."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepTogether, LongTable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from app.core.pdf_fonts import pdf_font, register_pdf_fonts

    register_pdf_fonts()
    body, bold = pdf_font("Helvetica"), pdf_font("Helvetica-Bold")

    def style(name: str, size: float, *, font: str = body, align: int = 0, leading: float | None = None):
        return ParagraphStyle(name, fontName=font, fontSize=size, leading=leading or size * 1.25, alignment=align)

    title = style("title", 13, font=bold, align=TA_CENTER)
    subtitle = style("subtitle", 9.5, align=TA_CENTER)
    label = style("label", 8.5)
    cell = style("cell", 7.5)
    cell_right = style("cell_right", 7.5, align=TA_RIGHT)
    head = style("head", 7, font=bold, align=TA_CENTER)
    section = style("section", 7.5, font=bold)

    def p(text: str, st: ParagraphStyle) -> Paragraph:
        return Paragraph(escape(text).replace("\n", "<br/>"), st)

    buffer = io.BytesIO()
    page = landscape(A4)
    doc = SimpleDocTemplate(
        buffer,
        pagesize=page,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=14 * mm,
        title=f"Протокол обр. 19 № {act.claim_number}",
        author=act.contractor or "",
    )
    width = page[0] - doc.leftMargin - doc.rightMargin

    period = (
        f"за периода от {act.period_from} до {act.period_to}"
        if act.period_from and act.period_to
        else f"към {act.period_to or act.claim_date}"
    )
    story: list[Any] = [
        p("ПРОТОКОЛ", title),
        p("за установяване на извършени строително-монтажни работи (акт обр. 19)", subtitle),
        p(f"№ {act.claim_number or BLANK[:12]} от {act.claim_date or BLANK[:12]}, {period}", subtitle),
        Spacer(1, 4 * mm),
    ]
    parties = [
        ("Обект:", act.project_name + (f", {act.site}" if act.site else "")),
        (
            "Договор:",
            " – ".join(x for x in (act.contract_code, act.contract_title) if x)
            + (f", стойност {bg_number(act.contract_value)} {act.currency}".rstrip() if act.contract_value else ""),
        ),
        ("Възложител:", act.employer or BLANK),
        ("Изпълнител:", act.contractor or BLANK),
        ("Строителен надзор:", act.supervisor or BLANK),
    ]
    head_table = Table(
        [[p(k, style("k", 8.5, font=bold)), p(v, label)] for k, v in parties],
        colWidths=[44 * mm, width - 44 * mm],
    )
    head_table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]))
    story += [head_table, Spacer(1, 4 * mm)]

    currency = f" ({act.currency})" if act.currency else ""
    headers = [p(h + (currency if h.startswith(("Единична", "Стойност")) else ""), head) for h in _HEADERS]
    numbers = [p(str(i), head) for i in range(1, len(_HEADERS) + 1)]
    data: list[list[Any]] = [headers, numbers]
    styles: list[tuple] = []
    current_section = None
    for row in act.rows:
        if row.section and row.section != current_section:
            current_section = row.section
            data.append([p(row.section, section)] + [""] * (len(_HEADERS) - 1))
            styles.append(("SPAN", (0, len(data) - 1), (-1, len(data) - 1)))
            styles.append(("BACKGROUND", (0, len(data) - 1), (-1, len(data) - 1), colors.HexColor("#f2f2f2")))
        data.append(
            [
                p(row.number, cell),
                p(row.code, cell),
                p(row.description, cell),
                p(row.unit, cell),
                p(bg_quantity(row.contract_qty), cell_right),
                p(bg_number(row.unit_rate), cell_right),
                p(bg_number(row.contract_value), cell_right),
                p(bg_quantity(row.period_qty), cell_right),
                p(bg_number(row.period_value), cell_right),
                p(bg_quantity(row.cumulative_qty), cell_right),
                p(bg_number(row.cumulative_value), cell_right),
            ]
        )
    total_row = len(data)
    data.append(
        [p("Общо без ДДС", style("tot", 7.5, font=bold))]
        + [""] * 5
        + [
            p(bg_number(act.contract_total), style("tr", 7.5, font=bold, align=TA_RIGHT)),
            "",
            p(bg_number(act.period_total), style("tr", 7.5, font=bold, align=TA_RIGHT)),
            "",
            p(bg_number(act.cumulative_total), style("tr", 7.5, font=bold, align=TA_RIGHT)),
        ]
    )
    styles.append(("SPAN", (0, total_row), (5, total_row)))

    fixed = [8 * mm, 18 * mm, 0, 13 * mm, 20 * mm, 20 * mm, 24 * mm, 20 * mm, 24 * mm, 20 * mm, 24 * mm]
    fixed[2] = width - sum(fixed)
    table = LongTable(data, colWidths=fixed, repeatRows=2)
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#555555")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("BACKGROUND", (0, 0), (-1, 1), colors.HexColor("#e6e6e6")),
                ("TOPPADDING", (0, 0), (-1, -1), 1.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
                ("LEFTPADDING", (0, 0), (-1, -1), 2),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                *styles,
            ]
        )
    )
    story.append(table)

    money = f" {act.currency}" if act.currency else ""
    summary: list[list[Any]] = [
        [
            p("Стойност на извършените работи за периода без ДДС:", label),
            p(bg_number(act.period_total) + money, cell_right),
        ]
    ]
    if act.vat_rate is not None and act.vat_amount is not None and act.period_total_with_vat is not None:
        summary += [
            [p(f"ДДС {bg_quantity(act.vat_rate)} %:", label), p(bg_number(act.vat_amount) + money, cell_right)],
            [
                p("Стойност за периода с ДДС:", style("b", 8.5, font=bold)),
                p(bg_number(act.period_total_with_vat) + money, style("br", 8.5, font=bold, align=TA_RIGHT)),
            ],
        ]
    if act.retention:
        summary.append(
            [p("Задържана гаранция по договора за периода:", label), p(bg_number(act.retention) + money, cell_right)]
        )
    summary_table = Table(summary, colWidths=[width - 60 * mm, 60 * mm], hAlign="RIGHT")
    summary_table.setStyle(TableStyle([("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]))

    def signer(role: str, name: str) -> list[Any]:
        return [p(role, style("sr", 8.5, font=bold)), p(name or "", label), p("Подпис: " + "." * 30, label)]

    signatures = Table(
        [
            [p("Подписали:", style("s", 8.5, font=bold)), "", ""],
            signer("За възложителя:", act.employer),
            signer("За изпълнителя:", act.contractor),
            signer("Строителен надзор:", act.supervisor),
        ],
        colWidths=[45 * mm, width - 45 * mm - 80 * mm, 80 * mm],
    )
    signatures.setStyle(TableStyle([("TOPPADDING", (0, 1), (-1, -1), 6), ("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
    # Totals and signatures stay together, so the signatures never sit alone
    # on a page above nothing.
    story.append(KeepTogether([Spacer(1, 4 * mm), summary_table, Spacer(1, 6 * mm), signatures]))

    def footer(canvas, document) -> None:  # noqa: ANN001
        canvas.saveState()
        canvas.setFont(body, 7)
        canvas.drawRightString(
            page[0] - document.rightMargin,
            8 * mm,
            f"Протокол обр. 19 № {act.claim_number} – стр. {document.page}",
        )
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
