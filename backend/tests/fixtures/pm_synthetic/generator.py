"""Top-level deterministic orchestrator for the PM Control synthetic fixture set (T02)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tests.fixtures.pm_synthetic.budget_cases import build_budget_rule_cases
from tests.fixtures.pm_synthetic.catalogue import build_activity_catalogue
from tests.fixtures.pm_synthetic.documents import generate_documents_and_drawings
from tests.fixtures.pm_synthetic.entities import (
    build_budgets,
    build_contragents,
    build_projects,
    build_reference_projects,
)
from tests.fixtures.pm_synthetic.intake_tree import generate_intake_tree
from tests.fixtures.pm_synthetic.qa_sets import (
    build_ask_content_questions,
    build_ask_numeric_questions,
    build_ask_unsupported_questions,
    build_find_queries,
)
from tests.fixtures.pm_synthetic.rng import (
    DEFAULT_SEED,
    SCHEMA_VERSION,
    sha256_bytes,
    sha256_file,
    write_canonical_json,
)


def build_structured_dataset(seed: int = DEFAULT_SEED) -> dict[str, Any]:
    """Build the pure in-memory structured synthetic dataset (no files written)."""
    catalogue = build_activity_catalogue(seed)
    contragents = build_contragents(seed)
    projects = build_projects(seed, contragents)
    reference_projects = build_reference_projects(seed, catalogue)
    budgets = build_budgets(seed, projects, catalogue)
    budget_cases = build_budget_rule_cases(seed, contragents)
    ask_unsupported = build_ask_unsupported_questions()
    ask_numeric = build_ask_numeric_questions(budget_cases)
    return {
        "seed": seed,
        "schema_version": SCHEMA_VERSION,
        "catalogue": catalogue,
        "contragents": contragents,
        "projects": projects,
        "reference_projects": reference_projects,
        "budgets": budgets,
        "budget_cases": budget_cases,
        "qa_ask_unsupported": ask_unsupported,
        "qa_ask_numeric": ask_numeric,
    }


def generate_synthetic_set(
    output_dir: Path,
    *,
    seed: int = DEFAULT_SEED,
    include_intake_tree: bool = True,
) -> dict[str, Any]:
    """Generate the complete deterministic synthetic fixture set into ``output_dir``.

    Writes all documents, reused DXF/IFC drawings, optional intake file tree,
    OCR ground truth, QA benchmark sets, and JSON expected results next to the
    generated files, returning the top-level manifest dictionary.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    expected_dir = output_dir / "expected"
    expected_dir.mkdir(parents=True, exist_ok=True)

    dataset = build_structured_dataset(seed)
    documents, ocr_ground_truth = generate_documents_and_drawings(
        seed=seed,
        output_dir=output_dir,
        projects=dataset["projects"],
        contragents=dataset["contragents"],
    )

    qa_find = build_find_queries(documents, dataset["contragents"])
    qa_ask_content = build_ask_content_questions(documents, dataset["contragents"])

    intake_expected: dict[str, Any] | None = None
    if include_intake_tree:
        intake_expected = generate_intake_tree(seed=seed, output_dir=output_dir)

    expected_files_payloads: dict[str, Any] = {
        "expected/catalogue.json": {
            "seed": seed,
            "schema_version": SCHEMA_VERSION,
            "activities": dataset["catalogue"],
        },
        "expected/projects_and_budgets.json": {
            "seed": seed,
            "schema_version": SCHEMA_VERSION,
            "contragents": dataset["contragents"],
            "projects": dataset["projects"],
            "reference_projects": dataset["reference_projects"],
            "budgets": dataset["budgets"],
        },
        "expected/budget_cases.json": {
            "seed": seed,
            "schema_version": SCHEMA_VERSION,
            "case_count": len(dataset["budget_cases"]),
            "cases": dataset["budget_cases"],
        },
        "expected/documents.json": {
            "seed": seed,
            "schema_version": SCHEMA_VERSION,
            "document_count": len(documents),
            "documents": documents,
        },
        "expected/ocr_ground_truth.json": {
            "seed": seed,
            "schema_version": SCHEMA_VERSION,
            "scanned_page_count": len(ocr_ground_truth),
            "pages": ocr_ground_truth,
        },
        "expected/qa_find.json": {
            "seed": seed,
            "schema_version": SCHEMA_VERSION,
            "query_count": len(qa_find),
            "queries": qa_find,
        },
        "expected/qa_ask_content.json": {
            "seed": seed,
            "schema_version": SCHEMA_VERSION,
            "question_count": len(qa_ask_content),
            "questions": qa_ask_content,
        },
        "expected/qa_ask_unsupported.json": {
            "seed": seed,
            "schema_version": SCHEMA_VERSION,
            "question_count": len(dataset["qa_ask_unsupported"]),
            "questions": dataset["qa_ask_unsupported"],
        },
        "expected/qa_ask_numeric.json": {
            "seed": seed,
            "schema_version": SCHEMA_VERSION,
            "question_count": len(dataset["qa_ask_numeric"]),
            "questions": dataset["qa_ask_numeric"],
        },
    }
    if intake_expected is not None:
        expected_files_payloads["expected/intake_tree.json"] = {
            "seed": seed,
            "schema_version": SCHEMA_VERSION,
            **intake_expected,
        }

    expected_file_digests: dict[str, dict[str, Any]] = {}
    for relpath, payload in expected_files_payloads.items():
        raw = write_canonical_json(output_dir / relpath, payload)
        expected_file_digests[relpath] = {"size_bytes": len(raw), "sha256": sha256_bytes(raw)}

    manifest: dict[str, Any] = {
        "seed": seed,
        "schema_version": SCHEMA_VERSION,
        "include_intake_tree": include_intake_tree,
        "counts": {
            "activities": len(dataset["catalogue"]),
            "contragents": len(dataset["contragents"]),
            "projects": len(dataset["projects"]),
            "reference_projects": len(dataset["reference_projects"]),
            "budget_versions": len(dataset["budgets"]),
            "budget_rule_cases": len(dataset["budget_cases"]),
            "documents_and_drawings": len(documents),
            "ocr_ground_truth_pages": len(ocr_ground_truth),
            "qa_find": len(qa_find),
            "qa_ask_content": len(qa_ask_content),
            "qa_ask_unsupported": len(dataset["qa_ask_unsupported"]),
            "qa_ask_numeric": len(dataset["qa_ask_numeric"]),
            "intake_live_files": intake_expected["total_live_files"] if intake_expected is not None else 0,
        },
        "documents": [
            {
                "doc_code": d["doc_code"],
                "file_relpath": d["file_relpath"],
                "size_bytes": d["size_bytes"],
                "sha256": d["sha256"],
            }
            for d in documents
        ],
        "expected_files": expected_file_digests,
    }
    write_canonical_json(output_dir / "manifest.json", manifest)
    return manifest


def collect_tree_digests(root: Path) -> dict[str, str]:
    """Compute ``{relative_posix_path: sha256}`` for every file under ``root``."""
    return {p.relative_to(root).as_posix(): sha256_file(p) for p in sorted(f for f in root.rglob("*") if f.is_file())}
