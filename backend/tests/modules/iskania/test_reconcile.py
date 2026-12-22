"""Two readings side by side: agreement proposes a value, disagreement blocks until resolved."""

from __future__ import annotations

import copy
from decimal import Decimal

from app.modules.iskania.reconcile import (
    build_fields,
    empty_fields,
    open_blockers,
    open_warnings,
    recompute,
    with_requester,
)
from tests.modules.iskania.factories import CLIENT, page, reading_b

PROFILE = {
    "display_name": "Обект Пример",
    "clients": [{"name": "Възложител Пример АД", "eik": CLIENT}],
    "budget_codes": [{"code": "02-100", "activity": "Груб строеж"}],
    "payment_types": [{"code": "СМР", "label": "Строително-монтажни работи"}],
    "default_requester": "инж. Пример",
    "money": {"currency": "EUR", "vat_rate": "20"},
}


def _group(*pages: tuple[str, str]) -> dict:
    return {
        "index": 0,
        "pages": [{"page_id": pid, "doc_type": dt, "state": "included", "reason": ""} for pid, dt in pages],
        "flags": [],
    }


def _invoice(**kw):
    base = {
        "doc_number": "0000004711",
        "issue_date": "2026-03-05",
        "refers_to_numbers": ["7"],
        "tax_base": "10 000,00",
        "vat": "2 000,00",
        "gross": "12 000,00",
    }
    base.update(kw)
    return page("f1p1", "invoice", **base)


def _settle(fields, disagreements, flags=(), issues=()):
    return recompute(
        copy.deepcopy(fields),
        copy.deepcopy(disagreements),
        profile_config=PROFILE,
        review_flags=list(flags),
        page_issues=list(issues),
    )


def test_agreeing_readings_give_a_request_with_no_blockers_but_the_retention_check() -> None:
    readings = {"f1p1": _invoice(), "f2p1": page("f2p1", "protocol", doc_number="7")}
    b = reading_b(
        work_amount="12 500,00",
        advance_applied="2 500,00",
        tax_base="10 000,00",
        vat="2 000,00",
        invoice_gross="12 000,00",
        retention="500,00",
    )
    fields, dis = build_fields(_group(("f1p1", "invoice"), ("f2p1", "protocol")), readings, b, PROFILE)
    assert fields["invoice_number"]["value"] == "0000004711"  # leading zeros kept
    assert fields["printed_tax_base"]["source"]["kind"] == "read_a+read_b"
    assert fields["budget_article"]["value"] == "02-100"
    fields, dis, payable = _settle(fields, dis)
    assert payable == Decimal("11500.00")
    assert [d["code"] for d in open_blockers(dis)] == ["retention_confirm"]


def test_retention_is_confirmed_once_and_stays_confirmed_while_unchanged() -> None:
    readings = {"f1p1": _invoice()}
    b = reading_b(
        work_amount="12 500,00",
        advance_applied="2 500,00",
        retention="500,00",
        tax_base="10 000,00",
        vat="2 000,00",
        invoice_gross="12 000,00",
    )
    fields, dis = build_fields(_group(("f1p1", "invoice")), readings, b, PROFILE)
    fields, dis, _ = _settle(fields, dis)
    for d in dis:
        if d["code"] == "retention_confirm":
            d["resolved"], d["resolution"] = True, {"by": "u", "note": "по договор"}
    fields, dis, _ = _settle(fields, dis)
    assert open_blockers(dis) == []
    fields["retention"] = {"state": "known", "value": "600.00", "source": {"kind": "engineer"}}
    fields, dis, _ = _settle(fields, dis)
    assert [d["code"] for d in open_blockers(dis)] == ["retention_confirm"]


def test_disagreeing_readings_block_until_the_engineer_sets_the_value() -> None:
    readings = {"f1p1": _invoice(vat="2 000,00")}
    b = reading_b(
        work_amount="10 000,00", advance_applied="", vat="2 100,00", tax_base="10 000,00", invoice_gross="12 000,00"
    )
    fields, dis = build_fields(_group(("f1p1", "invoice")), readings, b, PROFILE)
    assert fields["printed_vat"]["state"] == "unknown"
    assert fields["printed_vat"]["candidates"]["a"]["value"] == "2000.00"
    assert fields["printed_vat"]["candidates"]["b"]["value"] == "2100.00"
    fields, dis, _ = _settle(fields, dis)
    assert "a_b_mismatch" in [d["code"] for d in open_blockers(dis)]
    fields["printed_vat"] = {
        "state": "known",
        "value": "2000.00",
        "source": {"kind": "engineer"},
        "candidates": fields["printed_vat"]["candidates"],
    }
    fields, dis, _ = _settle(fields, dis)
    assert open_blockers(dis) == []


def test_one_reading_seeing_an_amount_the_other_calls_absent_is_a_conflict() -> None:
    readings = {"f1p1": _invoice(payable="")}
    b = reading_b(work_amount="10 000,00", explicit_payable="11 000,00")
    fields, dis = build_fields(_group(("f1p1", "invoice")), readings, b, PROFILE)
    assert any(d["code"] == "a_b_mismatch" and d["field"] == "printed_payable" for d in dis)


def test_issue_and_service_dates_are_kept_apart() -> None:
    readings = {"f1p1": _invoice(issue_date="2026-04-02", service_date="2026-03-31")}
    fields, dis = build_fields(_group(("f1p1", "invoice")), readings, reading_b(work_amount="10 000,00"), PROFILE)
    assert fields["invoice_date"]["value"] == "2026-04-02"
    assert fields["service_date"]["value"] == "2026-03-31"
    assert any(d["code"] == "date_mismatch" and d["acknowledgeable"] for d in dis)


def test_existing_cover_that_names_another_act_is_flagged_for_comparison() -> None:
    readings = {
        "f1p1": page("f1p1", "existing_cover", cover_refs=["0000004711", "57"]),
        "f1p2": _invoice(refers_to_numbers=["58"]),
        "f1p3": page("f1p3", "protocol", doc_number="58"),
    }
    readings["f1p2"] = readings["f1p2"].model_copy(update={"page_id": "f1p2"})
    group = {
        "index": 0,
        "flags": ["existing_cover"],
        "pages": [
            {"page_id": "f1p2", "doc_type": "invoice", "state": "included", "reason": ""},
            {"page_id": "f1p3", "doc_type": "protocol", "state": "included", "reason": ""},
            {"page_id": "f1p1", "doc_type": "existing_cover", "state": "excluded", "reason": "existing_cover"},
        ],
    }
    fields, dis = build_fields(group, readings, reading_b(work_amount="10 000,00"), PROFILE)
    mismatch = next(d for d in dis if d["code"] == "existing_cover_mismatch")
    assert "57" in mismatch["params"]["cover"]
    assert "58" in mismatch["params"]["documents"]
    _, dis, _ = _settle(fields, dis, flags=["existing_cover"])
    codes = [d["code"] for d in open_blockers(dis)]
    assert "existing_cover" in codes and "existing_cover_mismatch" in codes


def test_any_client_budget_article_or_payment_type_is_accepted() -> None:
    readings = {"f1p1": _invoice(client_eik="111222333")}
    fields, dis = build_fields(_group(("f1p1", "invoice")), readings, reading_b(work_amount="10 000,00"), PROFILE)
    fields["budget_article"] = {"value": "99-999", "source": {"kind": "engineer"}}
    fields["payment_type"] = {"value": "Друго", "source": {"kind": "engineer"}}
    _, dis, _ = _settle(fields, dis)
    about = {d["field"] for d in open_blockers(dis)}
    assert not about & {"client_eik", "client_name", "budget_article", "payment_type", "requester"}


def test_without_a_profile_only_the_document_itself_is_required() -> None:
    readings = {"f1p1": _invoice()}
    fields, dis = build_fields(_group(("f1p1", "invoice")), readings, reading_b(work_amount="10 000,00"), {})
    assert fields["budget_article"]["value"] == "" and fields["requester"]["value"] == ""
    _, dis, _ = recompute(fields, dis, profile_config={}, review_flags=[], page_issues=[])
    assert not [d for d in open_blockers(dis) if d["code"] == "missing_field"]


def test_unusual_documents_are_accepted_with_a_note() -> None:
    readings = {"f1p1": _invoice()}
    fields, dis = build_fields(_group(("f1p1", "invoice")), readings, reading_b(work_amount="10 000,00"), PROFILE)
    _, dis, _ = _settle(fields, dis, flags=["grouped_invoices", "credit_note"])
    flagged = [d for d in open_blockers(dis) if d["code"] == "manual_review"]
    assert {d["field"] for d in flagged} == {"grouped_invoices", "credit_note"}
    assert all(d["acknowledgeable"] for d in flagged)


def test_the_uploader_is_the_requester_unless_one_is_known() -> None:
    assert with_requester(empty_fields({}), "Иван Петров")["requester"] == {
        "value": "Иван Петров",
        "source": {"kind": "uploader", "page_id": ""},
        "candidates": {},
    }
    named = with_requester(empty_fields({"default_requester": "инж. Пример"}), "Иван Петров")
    assert named["requester"]["value"] == "инж. Пример"


def test_page_issues_and_missing_fields_are_blockers() -> None:
    fields, dis = build_fields(_group(), {}, None, PROFILE)
    _, dis, payable = _settle(fields, dis, issues=[{"code": "no_pages"}])
    codes = {(d["code"], d["field"]) for d in open_blockers(dis)}
    assert ("no_pages", "pages") in codes
    assert ("missing_field", "invoice_number") in codes
    assert ("unknown_value", "work_amount") in codes
    assert payable is None


def test_what_the_second_reading_noticed_is_a_warning_not_a_blocker() -> None:
    readings = {"f1p1": _invoice()}
    note = "Фактурата се позовава на протокол, който не е приложен."
    fields, dis = build_fields(
        _group(("f1p1", "invoice")), readings, reading_b(work_amount="10 000,00", concerns=[note]), PROFILE
    )
    _, dis, _ = _settle(fields, dis)
    assert "reading_concern" not in {d["code"] for d in open_blockers(dis)}
    assert [w["params"]["text"] for w in open_warnings(dis)] == [note]


def test_a_note_stored_as_blocking_by_an_earlier_version_no_longer_blocks() -> None:
    stored = {
        "id": "reading_concern",
        "code": "reading_concern",
        "field": "",
        "blocking": True,
        "params": {"text": "x"},
        "acknowledgeable": True,
        "resolved": False,
        "resolution": None,
        "origin": "reading",
    }
    assert open_blockers([stored]) == []
    assert open_warnings([stored])[0]["blocking"] is False
