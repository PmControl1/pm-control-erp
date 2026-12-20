"""Builders for invented readings. No value here comes from a real document."""

from __future__ import annotations

from typing import Any

from app.modules.iskania.grouping import PageRef
from app.modules.iskania.readings import PageReading, ReadingB

SUPPLIER_A = "999000111"
SUPPLIER_B = "999000333"
CLIENT = "999000222"


def money(value: str = "", presence: str | None = None, location: str = "") -> dict[str, str]:
    if presence is None:
        presence = "present" if value else "absent"
    return {"value": value, "presence": presence, "location": location}


def page(page_id: str, doc_type: str, **kw: Any) -> PageReading:
    data: dict[str, Any] = {
        "page_id": page_id,
        "doc_type": doc_type,
        "rotation": 0,
        "doc_number": "",
        "continues_doc_number": "",
        "refers_to_numbers": [],
        "supplier_name": "Изпълнител Пример ЕООД",
        "supplier_eik": SUPPLIER_A,
        "client_name": "Възложител Пример АД",
        "client_eik": CLIENT,
        "issue_date": "",
        "service_date": "",
        "period_from": "",
        "period_to": "",
        "description": "",
        "currency": "EUR",
        "vat_rate": "",
        "is_corrected_version": False,
        "has_handwritten_amendments": False,
        "has_signature": False,
        "tax_base": money(),
        "vat": money(),
        "gross": money(),
        "payable": money(),
        "cover_refs": [],
        "notes": "",
        "confidence": "high",
    }
    for key in ("tax_base", "vat", "gross", "payable"):
        if key in kw and isinstance(kw[key], str):
            kw[key] = money(kw[key])
    data.update(kw)
    return PageReading.model_validate(data)


def refs(*ids: str) -> list[PageRef]:
    out = []
    for order, pid in enumerate(ids):
        f, p = pid[1:].split("p")
        out.append(PageRef(pid, int(f), int(p), order))
    return out


def reading_b(**kw: Any) -> ReadingB:
    def m(value: str = "", page_id: str = "f1p1", presence: str | None = None) -> dict[str, str]:
        out = money(value, presence)
        out["page_id"] = page_id if value else ""
        return out

    data: dict[str, Any] = {
        "currency": "EUR",
        "vat_rate": "20",
        "work_gross": m(),
        "discount": m(),
        "work_amount": m(),
        "advance_applied": m(),
        "tax_base": m(),
        "vat": m(),
        "invoice_gross": m(),
        "retention": m(),
        "explicit_payable": m(),
        "other_adjustments": [],
        "retention_already_deducted_in_gross": False,
        "discount_already_in_work_amount": False,
        "corrected_versions_counted_once": True,
        "concerns": [],
    }
    for key, value in kw.items():
        if isinstance(value, str) and key not in ("currency", "vat_rate"):
            data[key] = m(value)
        else:
            data[key] = value
    return ReadingB.model_validate(data)
