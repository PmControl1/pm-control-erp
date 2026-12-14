"""Deterministic randomness, identifier, formatting, and binary-reproducibility helpers.

All synthetic fixture generation for PM Control derives from an explicit integer
``seed`` so two runs with the same seed produce byte-identical artefacts on every
platform (Windows, Linux, macOS).
"""

from __future__ import annotations

import hashlib
import io
import json
import random
import re
import uuid
import zipfile
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from app.core.party_identifiers.bg import branch_check_digit, check_eik, eik_check_digit

DEFAULT_SEED = 20270317
SCHEMA_VERSION = "1.0.0"

_CENT = Decimal("0.01")
_FIXED_ZIP_DT = (2027, 1, 15, 0, 0, 0)
_FIXED_UUID_NAMESPACE = uuid.UUID("a3f9e8b4-7c21-4d5e-9a12-8b6f3d0e4c17")

_BG_MONTHS: tuple[str, ...] = (
    "януари",
    "февруари",
    "март",
    "април",
    "май",
    "юни",
    "юли",
    "август",
    "септември",
    "октомври",
    "ноември",
    "декември",
)

# Synthetic bank codes used only for structurally valid (ISO 7064 MOD-97) test IBANs.
_SYNTHETIC_BANK_CODES: tuple[str, ...] = ("SYNB", "PMCB", "TEST", "DEMB")


def seeded_rng(seed: int, *scope: str) -> random.Random:
    """Return an isolated :class:`random.Random` scoped to ``(seed, *scope)``."""
    digest = hashlib.sha256(":".join([str(seed), *scope]).encode("utf-8")).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def deterministic_uuid(seed: int, *parts: str) -> str:
    """Return a deterministic UUIDv5 string for ``(seed, *parts)``."""
    name = "|".join([str(seed), *parts])
    return str(uuid.uuid5(_FIXED_UUID_NAMESPACE, name))


def anchor_date_for_seed(seed: int) -> date:
    """Return the deterministic anchor date for a synthetic run.

    Kept inside a function rather than a module-level constant so this shared
    fixture module never introduces a suite-wide clock anchor.
    """
    # Small deterministic offset within January 2027 so different seeds shift dates
    # cleanly without drifting across years or invalidating fixed case dates.
    day_offset = abs(seed) % 10
    return date(2027, 1, 10) + timedelta(days=day_offset)


def anchor_datetime_for_seed(seed: int) -> datetime:
    """Return a deterministic naive UTC datetime for document metadata."""
    d = anchor_date_for_seed(seed)
    return datetime(d.year, d.month, d.day, 9, 0, 0)


def generate_valid_eik(rng: random.Random, *, used: set[str] | None = None) -> str:
    """Generate a synthetic 9-digit Bulgarian ЕИК passing ``check_eik``."""
    seen = used if used is not None else set()
    for _ in range(1000):
        # Use 8-digit prefixes in 20000000..29999999 (standard legal-entity range)
        first_eight = f"2{rng.randrange(0, 10_000_000):07d}"
        if first_eight == "00000000":
            continue
        candidate = f"{first_eight}{eik_check_digit(first_eight)}"
        if candidate in seen:
            continue
        check = check_eik(candidate)
        if check.valid:
            seen.add(candidate)
            return candidate
    raise RuntimeError("Failed to generate a unique valid synthetic ЕИК")


def generate_valid_branch_eik(parent_eik: str, branch_index: int) -> str:
    """Generate a valid 13-digit Bulgarian branch ЕИК from a 9-digit parent ЕИК."""
    if len(parent_eik) != 9 or not parent_eik.isdigit():
        raise ValueError(f"Parent ЕИК must be 9 digits, got {parent_eik!r}")
    branch_code = f"{branch_index:03d}"
    digits_9_to_12 = parent_eik[8] + branch_code
    check = branch_check_digit(digits_9_to_12)
    candidate = f"{parent_eik}{branch_code}{check}"
    if not check_eik(candidate).valid:
        raise RuntimeError(f"Generated branch ЕИК {candidate!r} failed validation")
    return candidate


def generate_valid_bg_iban(rng: random.Random) -> str:
    """Generate a synthetic 22-character Bulgarian IBAN passing ISO 7064 MOD-97."""
    bank = _SYNTHETIC_BANK_CODES[rng.randrange(len(_SYNTHETIC_BANK_CODES))]
    branch = f"{rng.randrange(1000, 9999):04d}"
    acct_type = "10"
    acct_num = f"{rng.randrange(10_000_000, 99_999_999):08d}"
    bban = f"{bank}{branch}{acct_type}{acct_num}"
    rearranged = f"{bban}BG00"
    numeric = "".join(str(ord(ch) - 55) if ch.isalpha() else ch for ch in rearranged)
    check_digits = 98 - (int(numeric) % 97)
    return f"BG{check_digits:02d}{bban}"


def q2(value: Decimal | str | int) -> Decimal:
    """Round ``value`` half-up to two decimal places."""
    return Decimal(str(value)).quantize(_CENT, rounding=ROUND_HALF_UP)


def money_str(value: Decimal | str | int) -> str:
    """Canonical two-decimal string representation for JSON expected values."""
    return f"{q2(value):.2f}"


def format_bg_number(value: Decimal | str | int, places: int = 2) -> str:
    """Format a number with ASCII space thousands separators and a decimal comma.

    Example: ``Decimal("12300.00")`` -> ``"12 300,00"``.
    """
    quantum = Decimal(1).scaleb(-places)
    rounded = Decimal(str(value)).quantize(quantum, rounding=ROUND_HALF_UP)
    formatted = f"{rounded:,.{places}f}"
    return formatted.replace(",", " ").replace(".", ",")


def format_bg_date(d: date) -> str:
    """Format ``d`` as ``dd.mm.yyyy``."""
    return d.strftime("%d.%m.%Y")


def format_bg_long_date(d: date) -> str:
    """Format ``d`` as ``17 март 2027 г.``."""
    return f"{d.day} {_BG_MONTHS[d.month - 1]} {d.year} г."


def sha256_bytes(data: bytes) -> str:
    """Hex SHA-256 digest of ``data``."""
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """Hex SHA-256 digest of a file on disk, read in chunks."""
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def dumps_canonical_json(payload: Any) -> str:
    """Serialize ``payload`` to deterministic UTF-8 JSON with trailing LF."""
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def write_canonical_json(path: Path, payload: Any) -> bytes:
    """Write deterministic UTF-8 JSON (LF line endings) to ``path`` and return raw bytes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = dumps_canonical_json(payload).encode("utf-8")
    path.write_bytes(raw)
    return raw


def write_bytes_lf(path: Path, text: str) -> bytes:
    """Write UTF-8 text normalizing CRLF/CR to LF and return raw bytes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")
    path.write_bytes(raw)
    return raw


_CORE_XML_DATE_RE = re.compile(rb"(<dcterms:(?:created|modified)\b[^>]*>)[^<]*(</dcterms:(?:created|modified)>)")


def normalize_zip_bytes(raw_zip: bytes, *, core_xml_timestamp_iso: str | None = None) -> bytes:
    """Re-pack a ZIP archive (such as ``.xlsx``) with fixed timestamps and sorted entries.

    ``openpyxl`` embeds ``datetime.now()`` in ZIP member headers and overwrites
    ``docProps/core.xml`` ``<dcterms:modified>`` during ``save()``; normalizing both
    makes two generated workbooks 100% byte-identical.
    """
    src_buf = io.BytesIO(raw_zip)
    out_buf = io.BytesIO()
    with (
        zipfile.ZipFile(src_buf, "r") as zin,
        zipfile.ZipFile(out_buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zout,
    ):
        for name in sorted(zin.namelist()):
            data = zin.read(name)
            if core_xml_timestamp_iso is not None and name == "docProps/core.xml":
                ts_bytes = core_xml_timestamp_iso.encode("ascii")
                data = _CORE_XML_DATE_RE.sub(rb"\g<1>" + ts_bytes + rb"\g<2>", data)
            info = zipfile.ZipInfo(filename=name, date_time=_FIXED_ZIP_DT)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3  # Unix, independent of host OS
            info.external_attr = 0o644 << 16
            zout.writestr(info, data)
    return out_buf.getvalue()


_PDF_DATE_RE = re.compile(rb"/(CreationDate|ModDate)\s*\([^)]*\)")
_PDF_ID_RE = re.compile(rb"/ID\s*\[\s*<[0-9a-fA-F]+>\s*<[0-9a-fA-F]+>\s*\]")


def normalize_pdf_bytes(raw_pdf: bytes, *, seed_tag: str) -> bytes:
    """Normalize PDF header dates and trailer ``/ID`` when a reused helper omits ``invariant=1``.

    Used for ``bulgarian_demo_drawings.render_plan_pdf`` so reused drawings remain
    byte-identical across runs without altering ``app/core/bulgarian_demo_drawings.py``.
    Replacements preserve exact byte lengths so the PDF xref table offsets stay valid.
    """
    fixed_date = b"(D:20270115090000+00'00')"

    def _replace_date(match: re.Match[bytes]) -> bytes:
        original = match.group(0)
        key = b"/" + match.group(1) + b" "
        # Keep exact byte length so cross-reference byte offsets remain valid.
        replacement = key + fixed_date
        if len(replacement) < len(original):
            replacement += b" " * (len(original) - len(replacement))
        elif len(replacement) > len(original):
            # Fallback: trim timezone suffix inside parentheses to fit length
            inner_budget = len(original) - len(key) - 2
            replacement = key + b"(" + b"D:20270115090000Z"[:inner_budget].ljust(inner_budget, b"0") + b")"
        return replacement

    out = _PDF_DATE_RE.sub(_replace_date, raw_pdf)
    digest_hex = hashlib.md5(seed_tag.encode("utf-8"), usedforsecurity=False).hexdigest().encode("ascii")

    def _replace_id(match: re.Match[bytes]) -> bytes:
        original = match.group(0)
        hex_matches = list(re.finditer(rb"<([0-9a-fA-F]+)>", original))
        if len(hex_matches) != 2:
            return original
        result = bytearray(original)
        for hm in hex_matches:
            span_len = hm.end(1) - hm.start(1)
            rep = (digest_hex * ((span_len // len(digest_hex)) + 1))[:span_len]
            result[hm.start(1) : hm.end(1)] = rep
        return bytes(result)

    return _PDF_ID_RE.sub(_replace_id, out)


_DXF_HEADER_FIXED_VALUES: dict[str, str] = {
    "$TDCREATE": "2461420.375000000",
    "$TDUCREATE": "2461420.375000000",
    "$TDUPDATE": "2461420.375000000",
    "$TDUUPDATE": "2461420.375000000",
    "$TDINDWG": "0.000000000",
    "$TDUSRTIMER": "0.000000000",
}


_EZDXF_META_TS_RE = re.compile(
    r"^(\d+\.\d+\.\d+ @ )\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)


def normalize_dxf_text(raw_text: str, *, seed: int) -> str:
    """Replace ezdxf's wall-clock timestamps and random GUIDs with deterministic values.

    Preserves all geometry, layers, blocks, text entities, and DXF validity while
    guaranteeing byte-identical output across repeated calls to ``write_plan_dxf``.
    """
    fp_guid = "{" + deterministic_uuid(seed, "dxf", "fingerprint").upper() + "}"
    ver_guid = "{" + deterministic_uuid(seed, "dxf", "version").upper() + "}"
    fixed_meta_ts = anchor_datetime_for_seed(seed).strftime("%Y-%m-%dT%H:%M:%S.000000+00:00")
    guid_map = {
        "$FINGERPRINTGUID": fp_guid,
        "$VERSIONGUID": ver_guid,
    }
    lines = raw_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    idx = 0
    total = len(lines)
    while idx < total:
        key = lines[idx].strip()
        if idx + 2 < total and key in _DXF_HEADER_FIXED_VALUES:
            lines[idx + 2] = _DXF_HEADER_FIXED_VALUES[key]
            idx += 3
            continue
        if idx + 2 < total and key in guid_map:
            lines[idx + 2] = guid_map[key]
            idx += 3
            continue
        if _EZDXF_META_TS_RE.match(lines[idx]):
            lines[idx] = _EZDXF_META_TS_RE.sub(rf"\g<1>{fixed_meta_ts}", lines[idx])
        idx += 1
    return "\n".join(lines)
