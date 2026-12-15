"""Denylist scanner proving zero real-project strings appear in generated synthetic fixtures (R1).

Reads a newline-delimited UTF-8 denylist kept outside the repository (configured
via the ``PM_SYNTHETIC_DENYLIST_PATH`` environment variable) and checks every
generated filename, JSON payload, text/XML/EML/DXF/IFC file, PDF text layer,
XLSX cell value, and OCR ground-truth page text.
"""

from __future__ import annotations

import email
from collections.abc import Sequence
from dataclasses import dataclass
from email import policy
from pathlib import Path

from openpyxl import load_workbook
from pypdf import PdfReader

DENYLIST_ENV_VAR = "PM_SYNTHETIC_DENYLIST_PATH"

_TEXT_EXTENSIONS = frozenset({".json", ".txt", ".xml", ".dxf", ".ifc", ".csv", ".md"})


@dataclass(frozen=True)
class DenylistMatch:
    """One match of a denylisted term inside a generated synthetic artefact."""

    relpath: str
    location: str
    term: str


def load_denylist_terms(path: Path) -> list[str]:
    """Load non-empty, non-comment terms from an external UTF-8 denylist file."""
    terms: list[str] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        cleaned = raw_line.strip()
        if not cleaned or cleaned.startswith("#"):
            continue
        terms.append(cleaned)
    return terms


def _extract_strings_from_file(path: Path) -> list[tuple[str, str]]:
    """Extract ``(location, text)`` pairs from a generated file according to its type."""
    suffix = path.suffix.lower()
    if suffix in _TEXT_EXTENSIONS:
        return [("text", path.read_text(encoding="utf-8", errors="replace"))]

    if suffix == ".pdf":
        reader = PdfReader(str(path))
        chunks: list[tuple[str, str]] = []
        for page_no, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            if text:
                chunks.append((f"pdf_page_{page_no}", text))
        return chunks

    if suffix == ".xlsx":
        wb = load_workbook(str(path), data_only=True, read_only=True)
        try:
            chunks = []
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                cell_texts: list[str] = []
                for row in ws.iter_rows(values_only=True):
                    for value in row:
                        if value is not None:
                            cell_texts.append(str(value))
                if cell_texts:
                    chunks.append((f"xlsx_sheet:{sheet_name}", "\n".join(cell_texts)))
            return chunks
        finally:
            wb.close()

    if suffix == ".eml":
        msg = email.message_from_bytes(path.read_bytes(), policy=policy.default)
        chunks = [
            (
                "eml_headers",
                "\n".join(f"{k}: {v}" for k, v in msg.items()),
            )
        ]
        for idx, part in enumerate(msg.walk(), start=1):
            ctype = part.get_content_type()
            filename = part.get_filename()
            if filename:
                chunks.append((f"eml_part_{idx}_filename", filename))
            if ctype.startswith("text/"):
                payload = part.get_content()
                if isinstance(payload, str):
                    chunks.append((f"eml_part_{idx}_text", payload))
        return chunks

    if suffix == ".bin":
        # Large 9 MiB synthetic blobs repeat deterministic hex digests with an ASCII header.
        head = path.read_bytes()[:4096].decode("utf-8", errors="replace")
        return [("bin_header", head)]

    return []


def scan_directory_for_denylist(root: Path, terms: Sequence[str]) -> list[DenylistMatch]:
    """Return every case-insensitive occurrence of ``terms`` across all files under ``root``."""
    normalised_terms = [(term, term.casefold()) for term in terms if term.strip()]
    if not normalised_terms:
        return []

    matches: list[DenylistMatch] = []
    for file_path in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = file_path.relative_to(root).as_posix()
        rel_lower = rel.casefold()
        for raw_term, folded_term in normalised_terms:
            if folded_term in rel_lower:
                matches.append(DenylistMatch(relpath=rel, location="filename", term=raw_term))

        for location, text in _extract_strings_from_file(file_path):
            folded_text = text.casefold()
            for raw_term, folded_term in normalised_terms:
                if folded_term in folded_text:
                    matches.append(DenylistMatch(relpath=rel, location=location, term=raw_term))
    return matches
