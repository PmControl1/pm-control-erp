"""Synthetic documents drawn by the server: for the self-test, the test suite and demos.

Every name, identifier, number and amount here is invented. Nothing is copied
from, or modelled on, a real project or a real document.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field

from app.core.pdf_fonts import pdf_font


@dataclass
class SyntheticInvoice:
    number: str = "0000004711"
    date: str = "05.03.2026"
    supplier: str = "Изпълнител Пример ЕООД"
    supplier_eik: str = "999000111"
    client: str = "Възложител Пример АД"
    client_eik: str = "999000222"
    description: str = "Извършени СМР по акт № 7"
    work: str = "12 500,00"
    advance: str = "2 500,00"
    tax_base: str = "10 000,00"
    vat: str = "2 000,00"
    total: str = "12 000,00"
    act_refs: list[str] = field(default_factory=lambda: ["7"])


@dataclass
class SyntheticProtocol:
    number: str = "7"
    date: str = "28.02.2026"
    supplier: str = "Изпълнител Пример ЕООД"
    supplier_eik: str = "999000111"
    rows: list[tuple[str, str, str, str]] = field(
        default_factory=lambda: [
            ("Кофраж на плоча", "м2", "250", "5 000,00"),
            ("Армировка", "кг", "3 000", "4 500,00"),
            ("Бетон C25/30", "м3", "40", "3 000,00"),
        ]
    )
    total: str = "12 500,00"
    retention: str = "500,00"
    landscape: bool = False


def invoice_pdf(inv: SyntheticInvoice | None = None) -> bytes:
    inv = inv or SyntheticInvoice()
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, invariant=1)
    body, bold = pdf_font("Helvetica"), pdf_font("Helvetica-Bold")
    w, h = A4
    c.setFont(bold, 18)
    c.drawString(60, h - 70, "ФАКТУРА")
    c.setFont(body, 11)
    c.drawString(60, h - 92, f"№ {inv.number}   Дата: {inv.date}")
    c.drawString(60, h - 130, f"Доставчик: {inv.supplier}, ЕИК {inv.supplier_eik}")
    c.drawString(60, h - 148, f"Получател: {inv.client}, ЕИК {inv.client_eik}")
    c.drawString(60, h - 186, f"Основание: {inv.description}")
    c.drawString(60, h - 204, f"По акт №: {', '.join(inv.act_refs)}")
    y = h - 250
    for label, value in (
        ("Стойност на работите", inv.work),
        ("Приспаднат аванс", inv.advance),
        ("Данъчна основа", inv.tax_base),
        ("ДДС 20 %", inv.vat),
        ("Сума за плащане", inv.total),
    ):
        c.drawString(60, y, label)
        c.drawRightString(w - 60, y, f"{value} EUR")
        y -= 20
    c.setFont(body, 8)
    c.drawString(60, 60, "Синтетичен документ за тест. Не е истинска фактура.")
    c.showPage()
    c.save()
    return buf.getvalue()


def protocol_pdf(pr: SyntheticProtocol | None = None) -> bytes:
    pr = pr or SyntheticProtocol()
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.pdfgen import canvas

    size = landscape(A4) if pr.landscape else A4
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=size, invariant=1)
    body, bold = pdf_font("Helvetica"), pdf_font("Helvetica-Bold")
    w, h = size
    c.setFont(bold, 15)
    c.drawString(60, h - 70, f"ПРОТОКОЛ № {pr.number} за установяване на извършени работи")
    c.setFont(body, 11)
    c.drawString(60, h - 92, f"Дата: {pr.date}   Изпълнител: {pr.supplier}, ЕИК {pr.supplier_eik}")
    y = h - 130
    for name, unit, qty, amount in pr.rows:
        c.drawString(60, y, name)
        c.drawString(w - 300, y, unit)
        c.drawRightString(w - 180, y, qty)
        c.drawRightString(w - 60, y, amount)
        y -= 18
    c.setFont(bold, 11)
    c.drawString(60, y - 10, "Общо")
    c.drawRightString(w - 60, y - 10, f"{pr.total} EUR")
    c.setFont(body, 11)
    c.drawString(60, y - 34, f"Задържана гаранция за изпълнение: {pr.retention} EUR")
    c.setFont(body, 8)
    c.drawString(60, 40, "Синтетичен документ за тест. Не е истински протокол.")
    c.showPage()
    c.save()
    return buf.getvalue()
