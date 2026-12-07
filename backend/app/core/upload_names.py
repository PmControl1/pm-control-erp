# DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
# Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
"""Names for uploaded files: the one people see and the one kept on disk.

An uploaded name comes from the client and can be anything: a folder path,
control characters, 255 Cyrillic characters (510 bytes, past what a Linux
filename holds). Every upload path needs the same two answers, so they live
here. They started in the document store (PR #24); the CAD, drawing and PDF
takeoff uploads stored the raw name and failed with a server error on a long
one (AUD-029).
"""

from __future__ import annotations

import os
import re
import unicodedata

# Bidirectional-text controls can disguise an extension: "invoice\u202efdp.exe"
# is shown as "invoiceexe.pdf". They go, with the other control characters.
_BIDI_CONTROLS = frozenset("\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
NAME_MAX_CHARS = 255  # the String(255) name columns: documents, photos, drawings, models
DISK_NAME_MAX_BYTES = 150  # after the 12-character prefix; Linux allows 255 bytes per name


def sanitize_filename(name: str) -> str:
    """Remove path components and dangerous characters from filename."""
    name = os.path.basename(name)
    name = re.sub(r"[^\w.\-]", "_", name)
    if not name or name.startswith("."):
        name = "untitled"
    return name


def display_filename(name: str) -> str:
    """The name people see: the one they uploaded, without a folder path or
    control characters. Spaces, punctuation and every script stay as they
    were; only the copy on disk is reduced to safe characters
    (``disk_filename``). Reducing the shown name too turned "Протокол от
    оглед.pdf" into "Протокол_от_оглед.pdf" in every list."""
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if ch not in _BIDI_CONTROLS and unicodedata.category(ch) not in ("Cc", "Cs"))
    name = name.strip()
    if not name.strip("."):
        return "untitled"
    if len(name) > NAME_MAX_CHARS:
        stem, ext = os.path.splitext(name)
        ext = ext if len(ext) <= 20 else ""
        name = stem[: NAME_MAX_CHARS - len(ext)] + ext
    return name


def disk_filename(name: str) -> str:
    """The name a file gets on disk: safe characters only, and short enough
    for any filesystem however long the shown name is. A Windows user can
    send 255 characters, which in Cyrillic is 510 bytes; stored under that
    name the upload failed with "Failed to save file to disk"."""
    safe = sanitize_filename(name)
    if len(safe.encode()) <= DISK_NAME_MAX_BYTES:
        return safe
    stem, ext = os.path.splitext(safe)
    ext = ext if len(ext.encode()) <= 16 else ""
    stem = stem.encode()[: DISK_NAME_MAX_BYTES - len(ext.encode())].decode("utf-8", errors="ignore")
    return (stem or "file") + ext
