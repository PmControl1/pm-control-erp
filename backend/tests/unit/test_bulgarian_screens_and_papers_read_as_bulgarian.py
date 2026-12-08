"""What a Bulgarian team reads on screen and on paper (AUD-079, AUD-129).

* The BOQ template list sent ``position_count``; the page read ``positions``,
  so i18next printed the raw key ``boq.item_count`` on every card. The list
  also had no benchmark rate, which the cards print per m2. Both are sent now.
* Evidence-pack activity rows carried the stored event name as their title
  ("boq boq.boq.created") and kind, which reached the Bulgarian screen as
  "Boq.Boq.Created". The entity now travels apart, and the printed pack labels
  the action and the entity in the reader's language.
* The printed evidence pack had English and Turkish only, so a Bulgarian
  install printed it in English.
* The BOQ PDF's unit column header "Ед. м." wrapped onto two lines.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.core.register_export import ProjectHeader
from app.modules.boq.templates import TEMPLATES

PROJECT = ProjectHeader(name="Жилищна сграда Лозенец", code="BG-001", currency="EUR", country="BG")


def test_each_template_sends_its_counts_and_rate_per_m2() -> None:
    from app.modules.boq.service import BOQService

    listed = {t.id: t for t in BOQService.__new__(BOQService).list_templates()}
    residential = TEMPLATES["residential"]
    expected = sum(
        float(pos.get("qty_factor", 0) or 0) * float(pos.get("rate", 0) or 0)
        for sec in residential["sections"]
        for pos in sec["positions"]
    )
    assert listed["residential"].position_count == sum(len(sec["positions"]) for sec in residential["sections"])
    assert float(listed["residential"].avg_cost_per_m2) == pytest.approx(round(expected, 2))
    assert all(t.avg_cost_per_m2 > 0 for t in listed.values())
    # Money travels as a decimal string, like every other amount in the API.
    assert isinstance(listed["residential"].model_dump(mode="json")["avg_cost_per_m2"], str)


def _pack(*entries: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(sections=[SimpleNamespace(name="timeline", entries=list(entries))])


def _activity(action: str, entity: str) -> SimpleNamespace:
    from app.modules.claims_evidence.evidence_pack import EvidenceEntry

    return EvidenceEntry(
        ref_id="00000000-0000-0000-0000-000000000001",
        source_module="boq",
        kind=action,
        title="",
        occurred_at="2026-11-02T09:00:00+00:00",
        entity_type=entity,
    )


def _rows(pack: SimpleNamespace, locale: str):
    from app.modules.claims_evidence.pdf_export import evidence_pack_register

    doc = evidence_pack_register(pack, project=PROJECT, locale=locale, generated="2026-12-08 10:00 UTC")
    return doc, doc.rows


def test_a_printed_activity_row_names_the_action_and_entity_in_bulgarian() -> None:
    doc, rows = _rows(_pack(_activity("boq.boq.created", "boq")), "bg")
    (row,) = rows
    assert row[3] == "Създадено"
    assert row[4] == "Количествено-стойностна сметка"
    assert doc.title == "Пакет с доказателства"
    assert "boq.boq.created" not in str(row)


def test_english_and_turkish_get_words_too_not_the_event_name() -> None:
    for locale in ("en", "tr"):
        _doc, rows = _rows(_pack(_activity("boq.position.updated", "position")), locale)
        (row,) = rows
        assert "." not in row[3], row[3]  # English words; Turkish falls back to them
        assert row[3] == "Updated"
        assert row[4] == "Position"


def test_a_namespaced_entity_is_named_by_its_last_segment() -> None:
    # The activity log stores "boq", "boq.boq" and "procurement.po" alike.
    for entity, word in (("boq.boq", "Количествено-стойностна сметка"), ("procurement.po", "Поръчка за доставка")):
        _doc, rows = _rows(_pack(_activity("boq.boq.created", entity)), "bg")
        assert rows[0][4] == word


def test_an_unknown_action_or_entity_prints_humanized() -> None:
    _doc, rows = _rows(_pack(_activity("eac.run.reran_overnight", "eac_run")), "bg")
    (row,) = rows
    assert row[3] == "Reran overnight"
    assert row[4] == "Eac run"


def test_a_bulgarian_reader_gets_the_bulgarian_pack() -> None:
    from app.modules.claims_evidence.pdf_translations import SUPPORTED_PDF_LOCALES, resolve_pdf_locale

    assert "bg" in SUPPORTED_PDF_LOCALES
    assert resolve_pdf_locale(None, "bg-BG,bg;q=0.9,en;q=0.5") == "bg"


def test_the_api_carries_the_entity_apart() -> None:
    from app.modules.claims_evidence.schemas import EvidenceEntryOut

    out = EvidenceEntryOut.model_validate(_activity("boq.boq.created", "boq"))
    assert out.entity_type == "boq"
    assert out.title == ""


def test_the_boq_pdf_unit_header_is_one_word() -> None:
    from app.modules.boq import pdf_export

    assert pdf_export._PDF_LABELS["bg"]["unit"] == "Мярка"
