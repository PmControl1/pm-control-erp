"""Grouping pages into proposed requests: every page accounted for, with a reason."""

from __future__ import annotations

from app.modules.iskania.grouping import group_pages, norm_number
from tests.modules.iskania.factories import CLIENT, SUPPLIER_A, SUPPLIER_B, page, refs


def _all_pages(result) -> list[str]:
    ids = [p["page_id"] for g in result.groups for p in g.pages]
    ids += [p["page_id"] for p in result.pool]
    return ids


def test_number_comparison_ignores_marks_spaces_and_leading_zeros() -> None:
    assert norm_number("№ 0000004711") == norm_number("4711")
    assert norm_number("58") != norm_number("57")
    assert norm_number("12-П") == norm_number("12 П")


def test_single_packet_invoice_and_protocol_by_reference() -> None:
    readings = {
        "f1p1": page("f1p1", "invoice", doc_number="0000000101", refers_to_numbers=["7"], tax_base="10 000,00"),
        "f2p1": page("f2p1", "protocol", doc_number="7"),
    }
    result = group_pages(refs("f1p1", "f2p1"), readings, client_eiks={CLIENT})
    assert len(result.groups) == 1
    g = result.groups[0]
    assert [p["page_id"] for p in g.pages] == ["f1p1", "f2p1"]
    assert all(p["state"] == "included" for p in g.pages)
    assert {"page_id": "f2p1", "how": "reference"} in g.links
    assert result.pool == []


def test_upload_order_does_not_matter() -> None:
    readings = {
        "f1p1": page("f1p1", "protocol", doc_number="7"),
        "f2p1": page("f2p1", "invoice", doc_number="101", refers_to_numbers=["7"]),
    }
    result = group_pages(refs("f1p1", "f2p1"), readings)
    assert len(result.groups) == 1
    assert [p["page_id"] for p in result.groups[0].pages] == ["f2p1", "f1p1"]


def test_both_pages_of_a_two_page_invoice_stay_together() -> None:
    readings = {
        "f1p1": page("f1p1", "invoice", doc_number="202"),
        "f1p2": page("f1p2", "invoice_continuation", continues_doc_number="202"),
    }
    result = group_pages(refs("f1p1", "f1p2"), readings)
    assert [p["page_id"] for p in result.groups[0].pages] == ["f1p1", "f1p2"]
    assert result.groups[0].pages[1]["doc_type"] == "invoice_continuation"


def test_equal_invoices_from_one_supplier_stay_separate() -> None:
    readings = {
        "f1p1": page("f1p1", "invoice", doc_number="301", refers_to_numbers=["31"], tax_base="1 100,00"),
        "f2p1": page("f2p1", "invoice", doc_number="302", refers_to_numbers=["32"], tax_base="1 100,00"),
        "f3p1": page("f3p1", "protocol", doc_number="32", tax_base="1 100,00"),
        "f4p1": page("f4p1", "protocol", doc_number="31", tax_base="1 100,00"),
    }
    result = group_pages(refs("f1p1", "f2p1", "f3p1", "f4p1"), readings)
    assert len(result.groups) == 2
    by_invoice = {g.pages[0]["page_id"]: [p["page_id"] for p in g.pages] for g in result.groups}
    assert by_invoice == {"f1p1": ["f1p1", "f4p1"], "f2p1": ["f2p1", "f3p1"]}


def test_supplier_and_amount_alone_never_attach_a_page() -> None:
    readings = {
        "f1p1": page("f1p1", "invoice", doc_number="401", tax_base="900,00", issue_date="2026-02-01"),
        "f2p1": page("f2p1", "invoice", doc_number="402", tax_base="900,00", issue_date="2026-02-01"),
        "f3p1": page("f3p1", "protocol", doc_number="41", tax_base="900,00"),
    }
    result = group_pages(refs("f1p1", "f2p1", "f3p1"), readings)
    held = {p["page_id"]: p for p in result.pool}
    assert held["f3p1"]["state"] == "held"
    assert held["f3p1"]["reason"] == "ambiguous"
    assert sorted(held["f3p1"]["candidates"]) == [0, 1]


def test_supplier_period_and_amount_together_attach() -> None:
    readings = {
        "f1p1": page("f1p1", "invoice", doc_number="501", tax_base="5 000,00", service_date="2026-03-31"),
        "f2p1": page(
            "f2p1", "invoice", doc_number="502", supplier_eik=SUPPLIER_B, tax_base="5 000,00", service_date="2026-03-31"
        ),
        "f3p1": page(
            "f3p1", "protocol", doc_number="51", tax_base="6 000,00", period_from="2026-03-01", period_to="2026-03-31"
        ),
    }
    result = group_pages(refs("f1p1", "f2p1", "f3p1"), readings)
    g = next(g for g in result.groups if g.pages[0]["page_id"] == "f1p1")
    assert "f3p1" in [p["page_id"] for p in g.pages]
    assert {"page_id": "f3p1", "how": "supplier_period_amount"} in g.links


def test_corrected_protocol_keeps_both_versions_and_flags_them() -> None:
    readings = {
        "f1p1": page("f1p1", "invoice", doc_number="601", refers_to_numbers=["6"]),
        "f2p1": page("f2p1", "protocol", doc_number="6"),
        "f3p1": page(
            "f3p1", "handwritten_version", doc_number="6", is_corrected_version=True, has_handwritten_amendments=True
        ),
    }
    result = group_pages(refs("f1p1", "f2p1", "f3p1"), readings)
    g = result.groups[0]
    assert {p["page_id"] for p in g.pages} == {"f1p1", "f2p1", "f3p1"}
    assert all(p["state"] == "included" for p in g.pages)
    assert "corrected_version" in g.flags
    assert "handwritten_amendments" in g.flags


def test_settlement_sheet_stays_with_its_invoice() -> None:
    readings = {
        "f1p1": page("f1p1", "invoice", doc_number="701", refers_to_numbers=["71"]),
        "f1p2": page("f1p2", "protocol", doc_number="71"),
        "f1p3": page("f1p3", "settlement_22", doc_number="", refers_to_numbers=["701"]),
    }
    result = group_pages(refs("f1p1", "f1p2", "f1p3"), readings)
    assert [p["page_id"] for p in result.groups[0].pages] == ["f1p1", "f1p2", "f1p3"]


def test_existing_cover_is_kept_for_comparison_not_attached() -> None:
    readings = {
        "f1p1": page("f1p1", "existing_cover", cover_refs=["801", "57"]),
        "f1p2": page("f1p2", "invoice", doc_number="801", refers_to_numbers=["58"]),
        "f1p3": page("f1p3", "protocol", doc_number="58"),
    }
    result = group_pages(refs("f1p1", "f1p2", "f1p3"), readings)
    g = result.groups[0]
    cover = next(p for p in g.pages if p["page_id"] == "f1p1")
    assert cover["state"] == "excluded"
    assert cover["reason"] == "existing_cover"
    assert "existing_cover" in g.flags


def test_unclassified_page_is_held_not_dropped() -> None:
    readings = {
        "f1p1": page("f1p1", "invoice", doc_number="901"),
        "f2p1": page("f2p1", "invoice", doc_number="902", supplier_eik=SUPPLIER_B),
        "f3p1": page("f3p1", "unknown"),
        "f4p1": page("f4p1", "protocol", doc_number="77", supplier_eik="999000444"),
    }
    result = group_pages(refs("f1p1", "f2p1", "f3p1", "f4p1"), readings)
    assert {"page_id": "f3p1", "state": "held", "reason": "unclassified", "candidates": []} in result.pool
    assert {"page_id": "f4p1", "state": "held", "reason": "no_invoice", "candidates": []} in result.pool
    assert sorted(_all_pages(result)) == ["f1p1", "f2p1", "f3p1", "f4p1"]


def test_with_one_invoice_every_other_page_of_the_upload_joins_it() -> None:
    readings = {
        "f1p1": page("f1p1", "invoice", doc_number="903"),
        "f2p1": page("f2p1", "protocol", doc_number="19-6", supplier_eik=SUPPLIER_B),  # read the wrong party
        "f3p1": page("f3p1", "unknown"),
        "f4p1": page("f4p1", "invoice", doc_number="903"),  # the same invoice photographed twice
    }
    result = group_pages(refs("f1p1", "f2p1", "f3p1", "f4p1"), readings)
    assert len(result.groups) == 1
    g = result.groups[0]
    assert [p["page_id"] for p in g.pages] == ["f1p1", "f2p1", "f3p1"]
    assert all(p["state"] == "included" for p in g.pages)
    assert {"page_id": "f2p1", "how": "single_invoice"} in g.links
    assert result.pool == [{"page_id": "f4p1", "state": "excluded", "reason": "duplicate_copy", "candidates": []}]


def test_pages_photographed_one_by_one_stay_one_document() -> None:
    readings = {
        "f1p1": page("f1p1", "invoice", doc_number="904"),
        "f2p1": page("f2p1", "invoice_continuation"),
        "f3p1": page("f3p1", "invoice", doc_number="905", supplier_eik=SUPPLIER_B),
        "f4p1": page("f4p1", "invoice_continuation"),
    }
    result = group_pages(refs("f1p1", "f2p1", "f3p1", "f4p1"), readings)
    assert [[p["page_id"] for p in g.pages] for g in result.groups] == [["f1p1", "f2p1"], ["f3p1", "f4p1"]]
    assert result.pool == []


def test_second_copy_of_an_invoice_is_excluded_with_reason() -> None:
    readings = {
        "f1p1": page("f1p1", "invoice", doc_number="1001"),
        "f2p1": page("f2p1", "invoice", doc_number="01001"),
    }
    result = group_pages(refs("f1p1", "f2p1"), readings)
    assert len(result.groups) == 1
    assert result.pool == [{"page_id": "f2p1", "state": "excluded", "reason": "duplicate_copy", "candidates": []}]


def test_review_flags_for_cases_outside_the_first_version() -> None:
    readings = {
        "f1p1": page("f1p1", "invoice", doc_number="1101", client_eik="111222333"),
        "f2p1": page("f2p1", "invoice", doc_number="1102", vat_rate="9"),
        "f3p1": page("f3p1", "invoice", doc_number="1103", currency="BGN"),
        "f4p1": page("f4p1", "credit_note", doc_number="1104"),
    }
    result = group_pages(refs("f1p1", "f2p1", "f3p1", "f4p1"), readings, client_eiks={CLIENT})
    flags = {g.pages[0]["page_id"]: set(g.flags) for g in result.groups}
    assert "client_mismatch" in flags["f1p1"]
    assert "vat_treatment" in flags["f2p1"]
    assert "currency" in flags["f3p1"]
    assert "credit_note" in flags["f4p1"]


def test_every_page_comes_back_exactly_once() -> None:
    readings = {
        "f1p1": page("f1p1", "invoice", doc_number="1201", refers_to_numbers=["121"]),
        "f1p2": page("f1p2", "supporting"),
        "f2p1": page("f2p1", "protocol", doc_number="121"),
        "f2p2": page("f2p2", "protocol", doc_number=""),
        "f3p1": page("f3p1", "unknown"),
        "f3p2": page("f3p2", "existing_cover", cover_refs=["9999"]),
        "f4p1": page("f4p1", "protocol", doc_number="77", supplier_eik=SUPPLIER_B),
    }
    ids = list(readings)
    result = group_pages(refs(*ids), readings)
    assert sorted(_all_pages(result)) == sorted(ids)
    assert len(_all_pages(result)) == len(ids)
    held = {p["page_id"]: p["reason"] for p in result.pool}
    # The cover of another request stays out; with one invoice in the upload
    # everything else joins it, even a protocol that names another supplier.
    assert held == {"f3p2": "existing_cover_unmatched"}
    assert {"page_id": "f4p1", "how": "single_invoice"} in result.groups[0].links
    assert SUPPLIER_A  # keeps the import meaningful for readers
