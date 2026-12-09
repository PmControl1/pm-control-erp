# DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
# Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
"""String catalogue for the printed evidence pack.

An evidence pack is the chronological list of records that supports a claim
or a dispute: notices, correspondence, RFIs, variations, approvals. Printed,
it is the schedule of documents attached to the claim. Its fixed strings
live here, next to the renderer, the way
:mod:`app.modules.rfi.pdf_translations` keeps the RFI's.

English, Turkish and Bulgarian are in the catalogue; any other request
renders in English and the route says so in ``Content-Language``. The section,
kind and basis names are the ones the evidence screen of the interface uses.
Activity-log entries are printed as an action on an entity ("Създадено" on
"Количествена сметка"), from the ``verb`` and ``entity`` tables, instead of
the stored event name.
"""

from __future__ import annotations

from typing import Any

from app.core import register_export
from app.core.register_export import DocumentCatalogue, export_filename

__all__ = [
    "ACTIVITY_LABELS",
    "CATALOGUE",
    "DEFAULT_PDF_LOCALE",
    "SUPPORTED_PDF_LOCALES",
    "activity_label",
    "evidence_pack_filename",
    "normalize_pdf_locale",
    "resolve_pdf_locale",
    "tr",
]

DEFAULT_PDF_LOCALE = "en"

_STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "register_title": "Evidence Pack",
        "subject": "Subject",
        "basis": "Basis",
        "period_from": "Earliest record",
        "period_to": "Latest record",
        "digest": "Integrity code (SHA-256, first 16 characters)",
        "col_row": "No.",
        "col_record_id": "Record ID",
        "col_section": "Section",
        "col_date": "Date",
        "col_kind": "Record type",
        "col_title": "Title",
        "col_summary": "Summary",
        "col_reference": "Reference",
        "register_filename": "evidence-pack",
    },
    "tr": {
        "register_title": "Kanıt Paketi",
        "subject": "Konu",
        "basis": "Dayanak",
        "period_from": "İlk kayıt",
        "period_to": "Son kayıt",
        "digest": "Doğrulama kodu (SHA-256, ilk 16 karakter)",
        "col_row": "Sıra no.",
        "col_record_id": "Kayıt kimliği",
        "col_section": "Bölüm",
        "col_date": "Tarih",
        "col_kind": "Kayıt türü",
        "col_title": "Başlık",
        "col_summary": "Özet",
        "col_reference": "Referans",
        "register_filename": "kanit-paketi",
    },
    "bg": {
        "register_title": "Пакет с доказателства",
        "subject": "Предмет",
        "basis": "Основание",
        "period_from": "Най-ранен запис",
        "period_to": "Най-късен запис",
        "digest": "Код за цялост (SHA-256, първите 16 знака)",
        "col_row": "№",
        "col_record_id": "ID на запис",
        "col_section": "Раздел",
        "col_date": "Дата",
        "col_kind": "Вид запис",
        "col_title": "Заглавие",
        "col_summary": "Резюме",
        "col_reference": "Референция",
        "register_filename": "paket-s-dokazatelstva",
    },
}

# One entry per value in ``evidence_pack.SECTION_ORDER``, the record kinds of
# the change family, and the bases the evidence screen offers. A kind or a
# basis outside these tables prints as it was stored.
_LABELS: dict[str, dict[str, dict[str, str]]] = {
    "section": {
        "en": {
            "notices": "Notices",
            "correspondence": "Correspondence",
            "rfis": "RFIs",
            "variations": "Variations",
            "approvals": "Approvals",
            "delay": "Delay",
            "timeline": "Timeline",
            "other": "Other",
        },
        "tr": {
            "notices": "Bildirimler",
            "correspondence": "Yazışmalar",
            "rfis": "Bilgi Talepleri",
            "variations": "İlave İşler",
            "approvals": "Onaylar",
            "delay": "Gecikme",
            "timeline": "Zaman Çizelgesi",
            "other": "Diğer",
        },
        "bg": {
            "notices": "Уведомления",
            "correspondence": "Кореспонденция",
            "rfis": "Запитвания",
            "variations": "Анекси",
            "approvals": "Одобрения",
            "delay": "Забавяне",
            "timeline": "Хронология",
            "other": "Друго",
        },
    },
    "kind": {
        "en": {
            "notice": "Notice",
            "variation_notice": "Variation notice",
            "variation_request": "Variation request",
            "variation_order": "Variation order",
            "change_order": "Change order",
            "moc_entry": "Change record",
            "correspondence": "Correspondence",
        },
        "tr": {
            "notice": "Bildirim",
            "variation_notice": "İlave iş bildirimi",
            "variation_request": "İlave iş talebi",
            "variation_order": "İlave iş emri",
            "change_order": "Değişiklik emri",
            "moc_entry": "Değişiklik kaydı",
            "correspondence": "Yazışma",
        },
        "bg": {
            "notice": "Уведомление",
            "variation_notice": "Уведомление за анекс",
            "variation_request": "Оферта за анекс",
            "variation_order": "Анекс",
            "change_order": "Заповед за промяна",
            "moc_entry": "Запис за промяна",
            "correspondence": "Кореспонденция",
        },
    },
    "basis": {
        "en": {
            "dispute": "Dispute",
            "valuation": "Valuation",
            "delay": "Delay / extension of time",
            "general": "General record",
        },
        "tr": {
            "dispute": "Uyuşmazlık",
            "valuation": "Değerlendirme",
            "delay": "Gecikme / süre uzatımı",
            "general": "Genel kayıt",
        },
        "bg": {
            "dispute": "Спор",
            "valuation": "Остойностяване",
            "delay": "Забавяне / удължаване на срок",
            "general": "Общ запис",
        },
    },
}

CATALOGUE = DocumentCatalogue(_STRINGS, _LABELS, default=DEFAULT_PDF_LOCALE, furniture=register_export.FORM_FURNITURE)

#: Words for activity-log entries: the action (last segment of an event name
#: such as ``boq.boq.created``) and the entity it acted upon. Kept out of the
#: catalogue, which requires every language to be complete: a language without
#: a table (Turkish, for now) falls back to English, and an unknown code prints
#: humanized.
ACTIVITY_LABELS: dict[str, dict[str, dict[str, str]]] = {
    # The last segment of an activity event name ("boq.boq.created").
    "verb": {
        "en": {
            "created": "Created",
            "updated": "Updated",
            "deleted": "Deleted",
            "status_changed": "Status changed",
            "started": "Started",
            "cancelled": "Cancelled",
            "reassigned": "Reassigned",
            "submitted": "Submitted",
            "approved": "Approved",
            "rejected": "Rejected",
            "closed": "Closed",
            "issued": "Issued",
            "sent": "Sent",
            "assigned": "Assigned",
            "completed": "Completed",
            "duplicated": "Duplicated",
            "restored": "Restored",
            "archived": "Archived",
        },
        "bg": {
            "created": "Създадено",
            "updated": "Обновено",
            "deleted": "Изтрито",
            "status_changed": "Статусът е променен",
            "started": "Започнато",
            "cancelled": "Отменено",
            "reassigned": "Преназначено",
            "submitted": "Подадено",
            "approved": "Одобрено",
            "rejected": "Отхвърлено",
            "closed": "Затворено",
            "issued": "Издадено",
            "sent": "Изпратено",
            "assigned": "Възложено",
            "completed": "Завършено",
            "duplicated": "Дублирано",
            "restored": "Възстановено",
            "archived": "Архивирано",
        },
    },
    # What an activity entry acted upon (its ``entity_type``).
    "entity": {
        "en": {
            "project": "Project",
            "boq": "Bill of quantities",
            "position": "Position",
            "section": "Section",
            "rfi": "RFI",
            "task": "Task",
            "invoice": "Invoice",
            "contract": "Contract",
            "purchase_order": "Purchase order",
            "submittal": "Submittal",
            "ncr": "Non-conformance report",
            "transmittal": "Transmittal",
            "inspection": "Inspection",
            "user": "User",
            "meeting": "Meeting",
            "contact": "Contact",
            "variation_request": "Variation request",
            "punch_item": "Punch item",
            "tender_package": "Tender package",
            "subcontractor": "Subcontractor",
            "approval_instance": "Approval",
            "change_order": "Change order",
            "document": "Document",
            "file": "File",
            "file_comment": "File comment",
            "team": "Team",
            "rfq": "Request for quotation",
            "po": "Purchase order",
            "markup": "Markup",
        },
        "bg": {
            "project": "Проект",
            "boq": "Количествено-стойностна сметка",
            "position": "Позиция",
            "section": "Раздел",
            "rfi": "Запитване",
            "task": "Задача",
            "invoice": "Фактура",
            "contract": "Договор",
            "purchase_order": "Поръчка за доставка",
            "submittal": "Документ за одобрение",
            "ncr": "Доклад за несъответствие",
            "transmittal": "Предавателно писмо",
            "inspection": "Проверка",
            "user": "Потребител",
            "meeting": "Среща",
            "contact": "Контакт",
            "variation_request": "Оферта за анекс",
            "punch_item": "Забележка за отстраняване",
            "tender_package": "Тръжен пакет",
            "subcontractor": "Подизпълнител",
            "approval_instance": "Одобрение",
            "change_order": "Заповед за промяна",
            "document": "Документ",
            "file": "Файл",
            "file_comment": "Коментар към файл",
            "team": "Екип",
            "rfq": "Запитване за оферта",
            "po": "Поръчка за доставка",
            "markup": "Надценка",
        },
    },
}


def activity_label(table: str, code: str, locale: str) -> str:
    """The word for an activity ``verb`` or ``entity`` code in ``locale``."""
    # Stored as "boq", or namespaced as "boq.boq" / "procurement.po": the
    # last segment names the thing.
    key = (code or "").strip().lower().rsplit(".", 1)[-1]
    if not key:
        return ""
    by_locale = ACTIVITY_LABELS[table]
    return (
        by_locale.get(normalize_pdf_locale(locale), {}).get(key)
        or by_locale["en"].get(key)
        or key.replace("_", " ").capitalize()
    )


#: Languages the evidence pack can render; anything else is English.
SUPPORTED_PDF_LOCALES: tuple[str, ...] = CATALOGUE.supported


def normalize_pdf_locale(value: str | None) -> str:
    """Reduce a locale-ish value to a member of :data:`SUPPORTED_PDF_LOCALES`."""
    return CATALOGUE.normalize(value)


def resolve_pdf_locale(locale_param: str | None, accept_language: str | None) -> str:
    """Pick the document language: ``?locale=``, then ``Accept-Language``, then English."""
    return CATALOGUE.resolve(locale_param, accept_language)


def tr(locale: str, key: str, **params: Any) -> str:
    """Resolve ``key`` for ``locale``, falling back to English, then the key."""
    return CATALOGUE.tr(locale, key, **params)


def evidence_pack_filename(locale: str, extension: str) -> str:
    """Download filename for a pack, e.g. ``evidence-pack.pdf``."""
    return export_filename(tr(locale, "register_filename"), "evidence-pack", extension)
