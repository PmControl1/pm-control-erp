"""Acceptance and unit tests for the PM Control synthetic fixture generator (T02).

Covers:
- Byte-identical determinism for identical seeds (plus negative control with a different seed).
- External denylist verification via ``PM_SYNTHETIC_DENYLIST_PATH`` (skipped when unset in CI),
  plus always-on positive and negative controls for the denylist scanner.
- Activity catalogue, 3 projects with full area schedules, valid-checksum Bulgarian ЕИКs
  (9-digit and 13-digit branch) and IBANs, 2 reference projects, and 2-version budgets.
- All 25 normative budget calculation acceptance cases (budget-rules.md 6.4).
- All required document formats, scanned-page raster verification (zero PDF text layer),
  OCR ground truth, ruled-table extraction via ``pdfplumber``, EN 16931 XML e-invoice,
  KSS ``.xlsx``, 3-attachment ``.eml``, and reused DXF/IFC drawings.
- Intake file tree (2,001 small files, two distinct 9 MiB files, in-place replacement).
- QA benchmark sets (Find >= 60, Ask content >= 60, Ask unsupported >= 20, Ask numeric >= 20)
  with full corpus grounding checks and negative controls.
"""

from __future__ import annotations

import email
import json
import os
import subprocess
import sys
import time
from decimal import Decimal
from email import policy
from pathlib import Path
from typing import Any, cast

import defusedxml.ElementTree as DefusedET
import ezdxf.filemanagement
import pdfplumber
import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from app.core import bulgarian_demo_drawings as bg_drawings
from app.core.euro_conversion import to_euro
from app.core.party_identifiers.bg import REASON_CHECKSUM, bulgarian_party_id_problem, check_eik
from app.modules.einvoice.bank import is_iban
from tests.fixtures.pm_synthetic import (
    DEFAULT_SEED,
    DENYLIST_ENV_VAR,
    LARGE_FILE_SIZE_BYTES,
    SMALL_FILE_COUNT,
    apply_intake_replacement,
    collect_tree_digests,
    generate_synthetic_set,
    load_denylist_terms,
    scan_directory_for_denylist,
)
from tests.fixtures.pm_synthetic.rng import sha256_file

pytestmark = pytest.mark.unit


@pytest.fixture(scope="module")
def generated_full_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Materialize one complete synthetic set (with intake tree) once per test module."""
    out = tmp_path_factory.mktemp("pm_synthetic_full")
    generate_synthetic_set(out, seed=DEFAULT_SEED, include_intake_tree=True)
    return out


def _read_json(root: Path, relpath: str) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads((root / relpath).read_text(encoding="utf-8")))


def _extract_page_text_for_qa(
    root: Path,
    file_relpath: str,
    page: int,
    ocr_by_key: dict[tuple[str, int], str],
) -> str:
    """Extract verifiable text from a generated document at ``(file_relpath, page)``."""
    if (file_relpath, page) in ocr_by_key:
        return ocr_by_key[(file_relpath, page)]

    path = root / file_relpath
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        reader = PdfReader(str(path))
        return reader.pages[page - 1].extract_text() or ""
    if suffix == ".xlsx":
        wb = load_workbook(str(path), data_only=True, read_only=True)
        try:
            values: list[str] = []
            for name in wb.sheetnames:
                for row in wb[name].iter_rows(values_only=True):
                    for cell in row:
                        if cell is not None:
                            values.append(str(cell))
            return "\n".join(values)
        finally:
            wb.close()
    if suffix == ".eml":
        msg = email.message_from_bytes(path.read_bytes(), policy=policy.default)
        parts: list[str] = [f"{k}: {v}" for k, v in msg.items()]
        for part in msg.walk():
            if part.get_content_type().startswith("text/"):
                content = part.get_content()
                if isinstance(content, str):
                    parts.append(content)
        return "\n".join(parts)
    return path.read_text(encoding="utf-8", errors="replace")


# ── Acceptance Check 1: Byte-identical determinism ───────────────────────────


def test_same_seed_produces_byte_identical_files(tmp_path: Path) -> None:
    """Acceptance: generating twice with the same seed yields byte-identical files across the whole tree."""
    run1 = tmp_path / "run1"
    run2 = tmp_path / "run2"

    generate_synthetic_set(run1, seed=DEFAULT_SEED, include_intake_tree=True)
    # Pause > 1s so any accidental wall-clock timestamp in ZIP/PDF/DXF/JSON headers would diverge.
    time.sleep(1.1)
    generate_synthetic_set(run2, seed=DEFAULT_SEED, include_intake_tree=True)

    digests1 = collect_tree_digests(run1)
    digests2 = collect_tree_digests(run2)

    assert set(digests1.keys()) == set(digests2.keys())
    assert len(digests1) >= SMALL_FILE_COUNT + 25
    diffs = [k for k in sorted(digests1) if digests1[k] != digests2[k]]
    assert diffs == [], f"Non-deterministic files differed between runs: {diffs[:10]}"


def test_different_seed_changes_generated_outputs_negative_control(tmp_path: Path) -> None:
    """Negative control: a different seed must genuinely alter generated identifiers and file bytes."""
    run_a = tmp_path / "seed_a"
    run_b = tmp_path / "seed_b"

    generate_synthetic_set(run_a, seed=DEFAULT_SEED, include_intake_tree=False)
    generate_synthetic_set(run_b, seed=DEFAULT_SEED + 1, include_intake_tree=False)

    pb_a = _read_json(run_a, "expected/projects_and_budgets.json")
    pb_b = _read_json(run_b, "expected/projects_and_budgets.json")

    eiks_a = [c["eik"] for c in pb_a["contragents"]]
    eiks_b = [c["eik"] for c in pb_b["contragents"]]
    assert eiks_a != eiks_b
    assert collect_tree_digests(run_a) != collect_tree_digests(run_b)


# ── Acceptance Check 2: Denylist test + positive/negative controls ─────────


def test_external_denylist_has_zero_matches(generated_full_dir: Path) -> None:
    """Acceptance: no generated string matches the external denylist (skipped in CI when unset)."""
    env_path = os.environ.get(DENYLIST_ENV_VAR, "").strip()
    if not env_path:
        pytest.skip(f"{DENYLIST_ENV_VAR} is not set")

    denylist_file = Path(env_path)
    assert denylist_file.is_file(), f"Configured denylist path does not exist: {denylist_file}"
    terms = load_denylist_terms(denylist_file)
    matches = scan_directory_for_denylist(generated_full_dir, terms)
    # Never echo raw denylisted strings in assertion messages (R1).
    masked = [f"{m.relpath} ({m.location}, len={len(m.term)})" for m in matches[:10]]
    assert not matches, f"Found {len(matches)} denylist match(es): {masked}"


def test_denylist_scanner_positive_and_negative_controls(
    generated_full_dir: Path,
    tmp_path: Path,
) -> None:
    """Always-on positive and negative controls proving the denylist scanner detects leaks across formats."""
    # Positive control: synthetic strings absent from the entire generated set.
    clean_list = tmp_path / "clean_denylist.txt"
    clean_list.write_text(
        "# comment line\n\nUNMATCHED-PROJECT-OMEGA-999\nНесъществуващаФирма999\n",
        encoding="utf-8",
    )
    assert scan_directory_for_denylist(generated_full_dir, load_denylist_terms(clean_list)) == []

    # Negative controls: terms known to exist across JSON, PDF, OCR ground truth, XLSX, XML, EML.
    probe_terms = [
        "FACADE-731",  # OCR ground truth + expected JSON
        "1 480 000,00 EUR",  # digital PDF
        "Шлицова стена",  # JSON + XLSX
        "0000000812",  # XML e-invoice
        "SPR-2027-88",  # .eml message
    ]
    matches = scan_directory_for_denylist(generated_full_dir, probe_terms)
    matched_terms = {m.term for m in matches}
    assert matched_terms == set(probe_terms)


# ── Items 1–4: Catalogue, projects, contragents, references, budgets ───────


def test_catalogue_projects_contragents_references_and_budgets(generated_full_dir: Path) -> None:
    cat = _read_json(generated_full_dir, "expected/catalogue.json")["activities"]
    codes = {a["code"] for a in cat}
    assert {"01", "02", "02.1", "03.2", "04.1", "07"}.issubset(codes)
    assert len({a["id"] for a in cat}) == len(cat)

    pb = _read_json(generated_full_dir, "expected/projects_and_budgets.json")

    # 3 projects, each with all required area entries and exactly one RZP denominator.
    projects = pb["projects"]
    assert len(projects) == 3
    required_areas = {"rzp_with_basement", "garage", "ground_floor", "offices", "roof", "landscaping"}
    for project in projects:
        area_keys = {a["key"] for a in project["area_entries"]}
        assert required_areas.issubset(area_keys)
        denominators = [a for a in project["area_entries"] if a["is_rzp_denominator"]]
        assert len(denominators) == 1

    # Contragents with valid-checksum Bulgarian EIKs, VAT IDs, and IBANs.
    contragents = pb["contragents"]
    assert len(contragents) >= 10
    assert len({c["eik"] for c in contragents}) == len(contragents)
    branch_count = 0
    for c in contragents:
        assert check_eik(c["eik"]).valid, f"Invalid EIK for {c['key']}: {c['eik']}"
        assert bulgarian_party_id_problem(c["vat_id"]) is None
        assert is_iban(c["iban"]), f"Invalid IBAN for {c['key']}: {c['iban']}"
        # Negative control: flipping the last digit must fail the checksum check.
        bad_digit = str((int(c["eik"][-1]) + 1) % 10)
        corrupted = c["eik"][:-1] + bad_digit
        bad_check = check_eik(corrupted)
        assert not bad_check.valid and bad_check.reason == REASON_CHECKSUM
        if "branch_eik" in c:
            branch_count += 1
            assert len(c["branch_eik"]) == 13
            assert check_eik(c["branch_eik"]).valid
    assert branch_count >= 1

    # 2 reference projects with areas and rates only.
    refs = pb["reference_projects"]
    assert len(refs) == 2
    for ref in refs:
        assert "area_entries" in ref and "rates" in ref
        assert "commitments" not in ref and "payments" not in ref
        assert len(ref["rates"]) >= 10

    # Budgets in two versions (one approved, one draft), multi-line activities, area-linked bases.
    budgets = pb["budgets"]
    assert len(budgets) == 2
    statuses = {b["status"] for b in budgets}
    assert statuses == {"approved", "draft"}
    approved = next(b for b in budgets if b["status"] == "approved")
    draft = next(b for b in budgets if b["status"] == "draft")

    assert approved["snapshot_rzp_area_m2"] is not None
    assert all(line["snapshot_basis_quantity"] is not None for line in approved["lines"])
    assert draft["snapshot_rzp_area_m2"] is None
    assert all(line["snapshot_basis_quantity"] is None for line in draft["lines"])

    # Verify multi-line activities and summed area bases.
    assert approved["expected_totals"]["by_activity"]["03.2"]["line_count"] == 3
    assert approved["expected_totals"]["by_activity"]["03.2"]["single_unit_rate"] is None
    assert any(len(line["basis_area_keys"]) >= 2 for line in approved["lines"])
    assert any(line["basis_kind"] == "contingency_pct" for line in approved["lines"])


# ── Item 5: All 25 Budget Rules 6.4 Acceptance Cases ───────────────────────


def test_all_25_budget_rule_cases_present_and_normatively_accurate(generated_full_dir: Path) -> None:
    payload = _read_json(generated_full_dir, "expected/budget_cases.json")
    cases = payload["cases"]
    assert payload["case_count"] == 25
    assert [c["case_number"] for c in cases] == list(range(1, 26))

    by_num = {c["case_number"]: c for c in cases}

    # Verify key normative invariants across all 25 cases.
    assert by_num[1]["expected"]["activity"]["certified"] == "50000.00"
    assert by_num[1]["expected"]["activity"]["unpaid"] == "10000.00"
    assert by_num[1]["expected"]["activity"]["forecast"] == "85000.00"
    assert by_num[1]["expected"]["activity"]["remaining_work"] == "35000.00"
    assert by_num[1]["expected"]["activity"]["saving"] == "15000.00"
    assert by_num[1]["expected"]["activity"]["cash_still_to_pay"] == "45000.00"

    assert by_num[2]["expected"]["activity"]["advance_outstanding"] == "20000.00"
    assert by_num[2]["expected"]["activity"]["forecast"] == "100000.00"
    assert by_num[2]["expected"]["activity"]["cash_still_to_pay"] == "80000.00"

    assert by_num[3]["expected"]["activity"]["paid"] == "44000.00"
    assert by_num[3]["expected"]["activity"]["advance_outstanding"] == "14000.00"

    # Case 4 (R14): no netting across contractors X and Y.
    assert by_num[4]["expected"]["activity"]["unpaid"] == "10000.00"
    assert by_num[4]["expected"]["activity"]["advance_outstanding"] == "10000.00"

    # Case 5: superseded award ignored.
    assert by_num[5]["expected"]["activity"]["committed"] == "85000.00"

    # Case 6: mode invoices + credit note.
    assert by_num[6]["inputs"]["commitments"][0]["certification_mode"] == "invoices"
    assert by_num[6]["expected"]["activity"]["certified"] == "8000.00"
    assert by_num[6]["expected"]["activity"]["remaining_work"] == "2000.00"

    # Case 7: variations.
    assert by_num[7]["expected"]["when_pending_excluded"]["forecast"] == "56000.00"
    assert by_num[7]["expected"]["when_pending_included"]["forecast"] == "60000.00"

    # Case 8, 9, 10, 11.
    assert by_num[8]["expected"]["commitment"]["forecast"] == "23000.00"
    assert by_num[8]["expected"]["commitment"]["remaining_work"] == "0.00"
    assert by_num[9]["expected"]["activity"]["forecast"] == "3000.00"
    assert by_num[10]["expected"]["unallocated_row"]["paid"] == "4000.00"
    assert by_num[11]["expected"]["parent"]["variance"] == "10000.00"
    assert by_num[11]["expected"]["parent"]["drawer_overruns"][0]["overrun"] == "5000.00"

    # Case 12, 13, 14, 15.
    assert by_num[12]["expected"]["activity_total"] == "620000.00"
    assert by_num[12]["expected"]["per_m2_rzp"] == "49.60"
    assert by_num[12]["expected"]["activity_single_unit_rate"] is None
    assert by_num[13]["expected"]["garage_line_amount"] == "88000.00"
    assert by_num[13]["expected"]["activity_total"] == "628000.00"
    assert by_num[13]["expected"]["per_m2_rzp"] == "50.24"
    assert by_num[14]["expected"]["activity_total"] == "450000.00"
    assert by_num[15]["expected"]["contingency_amount"] == "43400.00"
    assert by_num[15]["expected"]["budget_total"] == "663400.00"

    # Case 16: BGN -> EUR conversion verified directly through app.core.euro_conversion.to_euro.
    assert to_euro(Decimal(by_num[16]["inputs"]["source_amount"]), "BGN") == Decimal("10000.00")
    assert by_num[16]["expected"]["eur_amount"] == "10000.00"

    # Case 17, 18, 19.
    assert by_num[17]["expected"]["after_opening_position"]["unpaid"] == "20000.00"
    assert by_num[17]["expected"]["after_later_act"]["certified"] == "150000.00"
    assert by_num[17]["expected"]["after_later_act"]["unpaid"] == "50000.00"
    assert by_num[18]["expected"]["unpaid"] == "2500.00"
    assert by_num[18]["expected"]["retention_held"] == "2500.00"
    assert by_num[19]["expected"]["finance_journal_entries_created"] == 0

    # Case 20 (R14 multi-activity commitment-first).
    assert by_num[20]["expected"]["activities"]["A1"]["unpaid"] == "10000.00"
    assert by_num[20]["expected"]["activities"]["A2"]["unpaid"] == "0.00"
    assert by_num[20]["expected"]["activity_totals"]["advance_outstanding"] == "0.00"

    # Case 21, 22, 23, 24, 25.
    assert by_num[21]["expected"]["derived_net"] == "5000.00"
    assert by_num[21]["expected"]["derived_vat"] == "1000.00"
    assert by_num[22]["expected"]["variant_a"]["derived_net"] == "5000.00"
    assert by_num[22]["expected"]["variant_b"]["status"] == "draft"
    assert by_num[22]["expected"]["variant_b"]["counted_in_totals"] is False
    assert by_num[23]["expected"]["certified"] == "40000.00"
    assert by_num[23]["expected"]["unpaid"] == "10000.00"
    assert by_num[23]["expected"]["remaining_work"] == "0.00"
    assert by_num[24]["expected"]["unpaid"] == "20000.00"
    assert by_num[24]["expected"]["retention_held"] == "6000.00"
    assert by_num[25]["expected"]["approved_version"]["activity_total"] == "620000.00"
    assert by_num[25]["expected"]["recalculated_draft_version"]["activity_total"] == "628000.00"
    assert by_num[25]["expected"]["recalculated_draft_version"]["per_m2_rzp"] == "50.24"


# ── Items 6, 7, 8: Documents, OCR ground truth, and reused DXF/IFC ─────────


def test_documents_scanned_pages_and_ocr_ground_truth(generated_full_dir: Path) -> None:
    docs_data = _read_json(generated_full_dir, "expected/documents.json")
    docs_by_code = {d["doc_code"]: d for d in docs_data["documents"]}
    ocr_data = _read_json(generated_full_dir, "expected/ocr_ground_truth.json")
    ocr_by_key = {(p["doc_code"], p["page"]): p for p in ocr_data["pages"]}

    # 1. Mixed PDF whose page 2 is a genuine raster scanned image (ZERO PDF text layer).
    doc13_path = generated_full_dir / docs_by_code["DOC-13"]["file_relpath"]
    reader13 = PdfReader(str(doc13_path))
    assert len(reader13.pages) == 3
    assert "ПРИДРУЖИТЕЛНО ПИСМО" in (reader13.pages[0].extract_text() or "")
    assert (reader13.pages[1].extract_text() or "").strip() == ""
    assert len(reader13.pages[1].images) == 1
    assert "КОНТРОЛЕН ЛИСТ" in (reader13.pages[2].extract_text() or "")

    gt13 = ocr_by_key[("DOC-13", 2)]["expected_text"]
    assert "FACADE-731" in gt13
    assert "17 март 2027 г." in gt13

    # 2. Scanned bundle (Act 19 + invoice + gross-only payment order): all 3 pages pure raster images.
    doc14_path = generated_full_dir / docs_by_code["DOC-14"]["file_relpath"]
    reader14 = PdfReader(str(doc14_path))
    assert len(reader14.pages) == 3
    for idx, page in enumerate(reader14.pages, start=1):
        assert (page.extract_text() or "").strip() == "", f"Scanned bundle page {idx} must have no text layer"
        assert len(page.images) == 1

    gt14_p1 = ocr_by_key[("DOC-14", 1)]["expected_text"]
    gt14_p2 = ocr_by_key[("DOC-14", 2)]["expected_text"]
    gt14_p3 = ocr_by_key[("DOC-14", 3)]["expected_text"]
    assert "ПРОТОКОЛ ОБР. 19" in gt14_p1
    assert "ФАКТУРА № 0000000417" in gt14_p2
    assert "ПЛАТЕЖНО НАРЕЖДАНЕ" in gt14_p3
    assert "22 200,00 EUR" in gt14_p3
    # Payment order carries gross amount ONLY (no net/VAT breakdown).
    assert "18 500,00" not in gt14_p3
    assert "3 700,00" not in gt14_p3

    # 3. Bilingual invoice with space thousands separators ("12 300,00").
    doc15_text = PdfReader(str(generated_full_dir / docs_by_code["DOC-15"]["file_relpath"])).pages[0].extract_text()
    assert doc15_text is not None
    assert "ФАКТУРА / INVOICE" in doc15_text
    assert "12 300,00" in doc15_text
    assert "14 760,00" in doc15_text

    # 4. KSS .xlsx workbook.
    kss_path = generated_full_dir / docs_by_code["DOC-16"]["file_relpath"]
    wb = load_workbook(str(kss_path), data_only=True)
    try:
        ws = wb["КСС"]
        rows = list(ws.iter_rows(values_only=True))
        expected_total = Decimal(docs_by_code["DOC-16"]["expected_extraction"]["grand_total_net"])
        total_rows = [r for r in rows if r[2] == "ОБЩА СТОЙНОСТ БЕЗ ДДС (EUR)"]
        assert len(total_rows) == 1
        assert Decimal(str(total_rows[0][6])).quantize(Decimal("0.01")) == expected_total
    finally:
        wb.close()

    # 5. EN 16931 UBL 2.1 XML e-invoice.
    xml_path = generated_full_dir / docs_by_code["DOC-17"]["file_relpath"]
    root_el = DefusedET.fromstring(xml_path.read_bytes())
    assert root_el.tag.endswith("}Invoice")
    xml_text = xml_path.read_text(encoding="utf-8")
    assert "0000000812" in xml_text
    assert "17000.00" in xml_text
    assert "20400.00" in xml_text

    # 6. Ruled-table PDF verified with pdfplumber table extraction.
    table_pdf_path = generated_full_dir / docs_by_code["DOC-18"]["file_relpath"]
    with pdfplumber.open(str(table_pdf_path)) as pdf:
        tables = pdf.pages[0].extract_tables()
    assert len(tables) == 1
    extracted_table = tables[0]
    expected_table = docs_by_code["DOC-18"]["expected_extraction"]
    assert extracted_table[0] == expected_table["table_headers"]
    assert extracted_table[1:] == expected_table["table_rows"]

    # 7. .eml with exactly three attachments.
    eml_path = generated_full_dir / docs_by_code["DOC-19"]["file_relpath"]
    msg = email.message_from_bytes(eml_path.read_bytes(), policy=policy.default)
    attachments = list(msg.iter_attachments())
    assert len(attachments) == 3
    att_names = [a.get_filename() for a in attachments]
    expected_names = [a["filename"] for a in docs_by_code["DOC-19"]["expected_extraction"]["attachments"]]
    assert att_names == expected_names

    # 8. Reused DXF & IFC drawings from app.core.bulgarian_demo_drawings.
    dxf_path = generated_full_dir / docs_by_code["DRW-DXF-01"]["file_relpath"]
    dxf_doc = ezdxf.filemanagement.readfile(str(dxf_path))
    dxf_layer_names = {layer.dxf.name for layer in dxf_doc.layers}
    assert set(bg_drawings.DXF_LAYERS.keys()).issubset(dxf_layer_names)

    ifc_path = generated_full_dir / docs_by_code["DRW-IFC-01"]["file_relpath"]
    ifc_text = ifc_path.read_text(encoding="utf-8")
    assert ifc_text.startswith("ISO-10303-21;\n")
    assert "FILE_SCHEMA(('IFC2X3'));" in ifc_text
    assert ifc_text.count("=IFCSLAB(") == docs_by_code["DRW-IFC-01"]["expected_extraction"]["ifc_slab_count"]
    assert ifc_text.count("=IFCWALL(") == docs_by_code["DRW-IFC-01"]["expected_extraction"]["ifc_wall_count"]


# ── Item 9: Intake file tree ───────────────────────────────────────────────


def test_intake_tree_counts_large_pair_and_replacement(generated_full_dir: Path) -> None:
    out = generated_full_dir
    meta = _read_json(out, "expected/intake_tree.json")

    small_files = list((out / "intake_tree" / "small_batch").rglob("*.txt"))
    assert len(small_files) == SMALL_FILE_COUNT == 2001

    large_entries = meta["large_identical_size_files"]
    assert len(large_entries) == 2
    p_a = out / large_entries[0]["relpath"]
    p_b = out / large_entries[1]["relpath"]
    assert p_a.stat().st_size == LARGE_FILE_SIZE_BYTES == 9 * 1024 * 1024
    assert p_b.stat().st_size == LARGE_FILE_SIZE_BYTES == 9 * 1024 * 1024
    assert sha256_file(p_a) != sha256_file(p_b)

    rep = meta["replaced_file"]
    target = out / rep["target_relpath"]
    assert sha256_file(target) == rep["v1"]["sha256"]

    try:
        apply_intake_replacement(out, version=2)
        assert sha256_file(target) == rep["v2"]["sha256"]
        assert rep["v1"]["sha256"] != rep["v2"]["sha256"]
    finally:
        apply_intake_replacement(out, version=1)
    assert sha256_file(target) == rep["v1"]["sha256"]


# ── Item 10: Question sets grounded in generated documents & budget rules ──


def test_qa_sets_meet_minimum_counts_and_are_grounded_in_corpus(generated_full_dir: Path) -> None:
    qa_find = _read_json(generated_full_dir, "expected/qa_find.json")["queries"]
    qa_content = _read_json(generated_full_dir, "expected/qa_ask_content.json")["questions"]
    qa_unsup = _read_json(generated_full_dir, "expected/qa_ask_unsupported.json")["questions"]
    qa_num = _read_json(generated_full_dir, "expected/qa_ask_numeric.json")["questions"]

    assert len(qa_find) >= 60
    assert len(qa_content) >= 60
    assert len(qa_unsup) >= 20
    assert len(qa_num) >= 20

    ocr_data = _read_json(generated_full_dir, "expected/ocr_ground_truth.json")["pages"]
    ocr_by_key = {(p["file_relpath"], p["page"]): p["expected_text"] for p in ocr_data}

    # Positive control: every Find query's expected snippet exists on the cited document + page.
    text_cache: dict[tuple[str, int], str] = {}
    for q in qa_find:
        key = (q["expected_file_relpath"], q["expected_page"])
        if key not in text_cache:
            text_cache[key] = _extract_page_text_for_qa(generated_full_dir, key[0], key[1], ocr_by_key)
        assert q["expected_snippet"] in text_cache[key], f"{q['id']} snippet missing on {key}"

    # Positive control: every Ask content question's facts exist on the cited document + page.
    for q in qa_content:
        key = (q["expected_file_relpath"], q["expected_page"])
        if key not in text_cache:
            text_cache[key] = _extract_page_text_for_qa(generated_full_dir, key[0], key[1], ocr_by_key)
        page_text = text_cache[key]
        for fact in q["expected_facts"]:
            assert fact in page_text, f"{q['id']} fact {fact!r} missing on {key}"

    # Negative control: every Ask unsupported question's probe terms are absent from all generated docs.
    docs_meta = _read_json(generated_full_dir, "expected/documents.json")["documents"]
    full_corpus_parts: list[str] = []
    for doc in docs_meta:
        for page_no in range(1, doc["page_count"] + 1):
            full_corpus_parts.append(
                _extract_page_text_for_qa(generated_full_dir, doc["file_relpath"], page_no, ocr_by_key)
            )
    full_corpus_lower = "\n".join(full_corpus_parts).casefold()
    for q in qa_unsup:
        assert q["expected_behavior"] == "decline"
        for probe in q["absent_probe_terms"]:
            assert probe.casefold() not in full_corpus_lower, (
                f"Unsupported question {q['id']} probe {probe!r} unexpectedly appeared in corpus"
            )

    # Numeric questions cover all 25 budget rule cases.
    assert [q["budget_case_number"] for q in qa_num] == list(range(1, 26))


# ── CLI script: scripts/pm/make_synthetic_set.py ───────────────────────────


def test_cli_script_runs_and_enforces_determinism_and_denylist(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[3]
    script_path = repo_root / "scripts" / "pm" / "make_synthetic_set.py"
    out_dir = tmp_path / "cli_out"

    ok = subprocess.run(
        [
            sys.executable,
            str(script_path),
            "--output",
            str(out_dir),
            "--seed",
            str(DEFAULT_SEED),
            "--no-intake-tree",
            "--verify-determinism",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok.returncode == 0, ok.stderr
    summary = json.loads(ok.stdout)
    assert summary["determinism_verified"] is True
    assert summary["counts"]["budget_rule_cases"] == 25
    assert (out_dir / "manifest.json").is_file()

    # Negative control: denylist hit exits 1 without printing the denylisted string itself.
    secret_probe = "FACADE-731"
    deny_file = tmp_path / "deny.txt"
    deny_file.write_text(f"{secret_probe}\n", encoding="utf-8")
    blocked = subprocess.run(
        [
            sys.executable,
            str(script_path),
            "--output",
            str(out_dir),
            "--no-intake-tree",
            "--denylist",
            str(deny_file),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert blocked.returncode == 1
    assert secret_probe not in blocked.stderr
    assert secret_probe not in blocked.stdout
