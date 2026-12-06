# DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
# Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
"""Stdlib-only file-signature (magic-byte) sniffer.

Filename extensions are fully controlled by the uploader, so they provide
zero security guarantee. This module inspects the first few bytes of an
uploaded file and returns the detected format - or rejects mismatches
against the allowed set.

Covers the formats we actually accept across upload endpoints:
BIM / CAD (RVT, IFC, DWG, DXF, GLB), Documents (PDF, PNG, JPEG,
ZIP-based Office: XLSX / DOCX / PPTX), tabular (CSV, plain XML).

Design constraints:
- Pure stdlib - no python-magic / filetype / libmagic (libmagic on
  Windows is a pain; python-magic pulls native deps).
- ``detect`` reads at most 64 bytes. Safe to call on arbitrarily large
  files. ``find_executable`` looks further, into ZIP members and the OLE
  directory, to name programs a container carries (AUD-026).
- Returns a symbolic type token ("pdf", "zip", "ifc", …) rather than a
  MIME string so callers can match against a small enumerated set.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path, PurePosixPath
from typing import BinaryIO, Final

# Minimum bytes needed to identify every format we check. Callers can
# read this many upfront and pass the slice to ``detect``. 64 covers the
# DOS header up to the PE offset at 0x3C (see ``_native_executable``).
SIGNATURE_BYTES_REQUIRED: Final[int] = 64

# Bytes plain text is made of: printable ASCII plus tab, CR and LF.
_TEXT_BYTES: Final[frozenset[int]] = frozenset(range(0x20, 0x7F)) | {0x09, 0x0A, 0x0D}

# Names Windows, macOS, Linux and the common script hosts will run. A file
# with one of these names is refused at upload, and so is an archive that
# carries one.
EXECUTABLE_EXTENSIONS: Final[frozenset[str]] = frozenset(
    {
        ".exe", ".dll", ".com", ".scr", ".pif", ".cpl", ".sys", ".drv", ".ocx",
        ".msi", ".msp", ".mst", ".appx", ".msix", ".application", ".gadget",
        ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse",
        ".ws", ".wsf", ".wsh", ".hta", ".reg", ".scf", ".lnk", ".inf",
        ".sh", ".bash", ".command", ".jar", ".apk",
    }
)  # fmt: skip


# Mach-O, thin binaries in either byte order and 32 or 64 bits.
_MACH_O_THIN: Final[frozenset[bytes]] = frozenset(
    {b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe"}
)


def _native_executable(head: bytes) -> str | None:
    """Return ``exe``, ``elf`` or ``mach-o`` for a program, else ``None``.

    - Windows (PE and DOS): "MZ", then a binary DOS header. The loader needs
      nothing but "MZ" and, at 0x3C, the offset of the PE header. A header of
      text bytes only would put that offset past 538 MB (0x20202020), beyond
      every upload cap here, so "MZ" followed by any non-text byte in the
      first 64 is a program, NULs or not. Text that starts with "MZ" stays
      text.
    - Linux and other Unix: 7F "ELF".
    - macOS: the four Mach-O magics, and the universal ("fat") header
      CA FE BA BE with a small architecture count. Java class files share
      that magic but carry a version of 45 or more there, and are left alone.
    """
    if head[:2] == b"MZ" and any(b not in _TEXT_BYTES for b in head[2:SIGNATURE_BYTES_REQUIRED]):
        return "exe"
    if head[:4] == b"\x7fELF":
        return "elf"
    if head[:4] in _MACH_O_THIN:
        return "mach-o"
    if head[:4] in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf") and len(head) >= 8:
        if 0 < int.from_bytes(head[4:8], "big") < 45:
            return "mach-o"
    return None


def _script(head: bytes) -> str | None:
    """Return ``shellscript`` or ``batch`` for a script a shell would run."""
    text = head.lstrip(b"\xef\xbb\xbf")
    if text.startswith(b"#!"):
        return "shellscript"
    if text.lstrip(b" \t\r\n")[:9].lower() == b"@echo off":
        return "batch"
    return None


def detect(head: bytes) -> str | None:
    """Return a symbolic type token for *head* (first bytes of a file).

    Returns ``None`` if the signature is not recognised. ``head`` shorter
    than :data:`SIGNATURE_BYTES_REQUIRED` is tolerated - the function
    simply returns ``None`` for signatures that would need more bytes.
    """
    if not head:
        return None

    # - Native executables - checked first so that no renaming gets one
    # past an upload gate. Named rather than left as ``None``, because
    # ``None`` means "plain text, probably" and is let through.
    native = _native_executable(head) or _script(head)
    if native is not None:
        return native

    # - PDF - "%PDF-" at offset 0 (allows for a few bytes of leading
    # whitespace / BOM which some scanners emit).
    stripped = head.lstrip(b"\x00\xef\xbb\xbf \t\r\n")
    if stripped.startswith(b"%PDF-"):
        return "pdf"

    # - PNG - 89 50 4E 47 0D 0A 1A 0A
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"

    # - JPEG - FF D8 FF
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"

    # - GIF -
    if head.startswith(b"GIF87a") or head.startswith(b"GIF89a"):
        return "gif"

    # - WebP - RIFF....WEBP
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"

    # ISO-BMFF (HEIC/HEIF) - bytes 4..8 == "ftyp", brand at 8..12. Brand
    # whitelist split: HEIC brands → "heic", HEIF/AVIF-style brands → "heif".
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in (b"heic", b"heix", b"hevc", b"heim", b"hevx", b"heis", b"hevm"):
            return "heic"
        if brand in (b"mif1", b"msf1", b"avif", b"avis"):
            return "heif"

    # - TIFF - both endiannesses are valid magic; matters because cameras
    # in the wild emit either depending on architecture.
    if head[:4] == b"II*\x00" or head[:4] == b"MM\x00*":
        return "tiff"

    # - ZIP container (xlsx, docx, pptx, glb containers, some RVT
    # variants). Caller must inspect central directory for the exact
    # OOXML flavour if needed. We accept ``PK\x03\x04`` (local file
    # header) and the rarer ``PK\x05\x06`` / ``PK\x07\x08`` empty
    # / spanned signatures.
    if head[:4] in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"):
        return "zip"

    # - OLE compound document (legacy Office, RVT, many CAD files).
    if head[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return "ole"

    # - IFC step file - starts with "ISO-10303-21" (may have BOM).
    if stripped.startswith(b"ISO-10303-21"):
        return "ifc"

    # - DWG - "AC" followed by 4-digit version.
    if head[:2] == b"AC" and head[2:6].isdigit():
        return "dwg"

    # - DXF ASCII - optional leading whitespace then "0\nSECTION" or
    # "999\n" comment. Vector drawing-exchange text format.
    stripped_dxf = head.lstrip(b" \t\r\n\xef\xbb\xbf")
    if stripped_dxf[:2] == b"0\n" or stripped_dxf[:4] == b"999\n":
        return "dxf"

    # - GLB binary glTF - magic 0x46546C67 ("glTF").
    if head[:4] == b"glTF":
        return "glb"

    # - plain XML (GAEB files, IDS, BCF manifest, etc.).
    if stripped.startswith(b"<?xml") or stripped.startswith(b"<") and b">" in stripped[:256]:
        return "xml"

    return None


# Common upload-endpoint allow-lists. Keep them at the module level so
# they're easy to review - each endpoint imports the constant it needs
# rather than sprinkling magic literals through handlers.
ALLOWED_DOCUMENT_TYPES: Final[frozenset[str]] = frozenset({"pdf", "png", "jpeg", "gif", "webp", "zip", "ole", "xml"})
ALLOWED_BIM_TYPES: Final[frozenset[str]] = frozenset({"ole", "zip", "ifc", "glb", "xml"})
ALLOWED_DWG_TYPES: Final[frozenset[str]] = frozenset({"dwg", "dxf", "ole"})
ALLOWED_CAD_TYPES: Final[frozenset[str]] = ALLOWED_BIM_TYPES | ALLOWED_DWG_TYPES
ALLOWED_GAEB_TYPES: Final[frozenset[str]] = frozenset({"xml"})
ALLOWED_PHOTO_TYPES: Final[frozenset[str]] = frozenset({"jpeg", "png", "gif", "webp", "heic", "heif", "tiff"})

# Signature tokens that must NEVER be stored even if the surrounding
# allow-list would tolerate them. ``detect`` names native programs
# (``exe``, ``elf``, ``mach-o``) and scripts with a shebang or ``@echo off``
# (``shellscript``, ``batch``) whatever the file is called;
# ``find_executable`` adds installers (``msi``, an OLE container) and
# archives that carry a program.
BANNED_SIGNATURE_TOKENS: Final[frozenset[str]] = frozenset({"exe", "elf", "mach-o", "shellscript", "batch", "msi"})

# Mapping from detector tokens to canonical IANA MIME types. Used by
# upload paths that want to store an attacker-resistant MIME on the
# Document/Photo row: the request ``Content-Type`` header is fully
# controlled by the client, so we derive the stored value from the
# magic bytes we actually inspected.
_SIGNATURE_TO_MIME: Final[dict[str, str]] = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "heic": "image/heic",
    "heif": "image/heif",
    "tiff": "image/tiff",
    "zip": "application/zip",
    "ole": "application/x-ole-storage",
    "ifc": "application/x-step",
    "dwg": "image/vnd.dwg",
    "dxf": "image/vnd.dxf",
    "glb": "model/gltf-binary",
    "xml": "application/xml",
}


def mime_for_signature(detected: str | None) -> str:
    """Return the canonical MIME for a detector token.

    ``None`` and unknown tokens map to ``application/octet-stream``
    so the stored ``mime_type`` is never attacker-controlled.
    """
    if detected is None:
        return "application/octet-stream"
    return _SIGNATURE_TO_MIME.get(detected, "application/octet-stream")


class FileSignatureMismatch(ValueError):
    """Raised when an upload's magic bytes don't match the allowed set.

    ``filename``, ``detected`` and ``allowed`` carry the facts behind the English
    message so a caller can hand the UI a stable code and params instead.
    """

    def __init__(
        self,
        message: str,
        *,
        filename: str | None = None,
        detected: str | None = None,
        allowed: frozenset[str] = frozenset(),
    ):
        super().__init__(message)
        self.filename = filename
        self.detected = detected
        self.allowed = allowed


def require(head: bytes, allowed: frozenset[str], *, filename: str | None = None) -> str:
    """Detect *head* and raise :class:`FileSignatureMismatch` if not allowed.

    Returns the detected type token on success. ``filename`` (if given)
    is included in the error message for operator-friendly diagnostics.
    """
    detected = detect(head)
    if detected is None or detected not in allowed:
        label = f" ({filename})" if filename else ""
        raise FileSignatureMismatch(
            f"Uploaded file content does not match any allowed format{label}. "
            f"Detected signature: {detected or 'unknown'}. "
            f"Allowed: {', '.join(sorted(allowed))}",
            filename=filename,
            detected=detected,
            allowed=allowed,
        )
    return detected


# Root-storage CLSIDs of Windows Installer packages, patches and transforms
# ({000C1084,000C1086,000C1082}-0000-0000-C000-000000000046) as stored on disk.
_INSTALLER_CLSIDS: Final[frozenset[bytes]] = frozenset(
    bytes.fromhex(f"{code}0c00 0000 0000 c000 0000 0000 0046".replace(" ", "")) for code in ("8410", "8610", "8210")
)
_MAX_ZIP_MEMBERS: Final[int] = 5000
_MAX_NESTED_ARCHIVE_BYTES: Final[int] = 32 * 1024 * 1024
_MAX_ARCHIVE_DEPTH: Final[int] = 2


def has_executable_extension(name: str) -> bool:
    """True when any part of *name* (a path) ends in an executable extension."""
    return any(
        PurePosixPath(part).suffix.lower() in EXECUTABLE_EXTENSIONS for part in name.replace("\\", "/").split("/")
    )


def _ole_is_installer(fh: BinaryIO) -> bool:
    """True when an OLE compound file is an MSI, MSP or MST package."""
    fh.seek(0x1E)
    shift = int.from_bytes(fh.read(2), "little")
    if shift not in (9, 12):
        return False
    fh.seek(0x30)
    first_dir_sector = int.from_bytes(fh.read(4), "little")
    if first_dir_sector >= 0xFFFFFFFA:
        return False
    # The root storage is the first 128-byte directory entry; its CLSID sits at 0x50.
    fh.seek((first_dir_sector + 1) * (1 << shift) + 0x50)
    return fh.read(16) in _INSTALLER_CLSIDS


def _executable_in_zip(fh: BinaryIO, depth: int) -> str | None:
    """Name the first member of a ZIP that is, or carries, a program."""
    try:
        archive = zipfile.ZipFile(fh)
    except (zipfile.BadZipFile, OSError, ValueError):
        return None
    with archive:
        for index, info in enumerate(archive.infolist()):
            if index >= _MAX_ZIP_MEMBERS:
                return f"{info.filename} (archive has more than {_MAX_ZIP_MEMBERS} entries)"
            if has_executable_extension(info.filename):
                return info.filename
            if info.is_dir() or info.file_size == 0:
                continue
            try:
                with archive.open(info) as member:
                    head = member.read(SIGNATURE_BYTES_REQUIRED)
                    inner = detect(head)
                    if inner in BANNED_SIGNATURE_TOKENS:
                        return info.filename
                    if (
                        inner in ("zip", "ole")
                        and depth < _MAX_ARCHIVE_DEPTH
                        and info.file_size <= _MAX_NESTED_ARCHIVE_BYTES
                    ):
                        nested = _find_executable(io.BytesIO(head + member.read()), depth + 1)
                        if nested is not None:
                            return f"{info.filename}/{nested}"
            except (zipfile.BadZipFile, NotImplementedError, RuntimeError, OSError, ValueError):
                # Encrypted or an unsupported compression: the member can't be
                # read here, and it can't be opened by the app either.
                continue
    return None


def _find_executable(fh: BinaryIO, depth: int = 0) -> str | None:
    fh.seek(0)
    head = fh.read(SIGNATURE_BYTES_REQUIRED)
    token = detect(head)
    if token in BANNED_SIGNATURE_TOKENS:
        return token
    if token == "ole" and _ole_is_installer(fh):
        return "msi"
    if token == "zip":
        member = _executable_in_zip(fh, depth)
        if member is not None:
            return f"zip:{member}" if depth == 0 else member
    return None


def find_executable(source: bytes | Path, filename: str | None = None) -> str | None:
    """Return what makes *source* a program, or ``None`` when it is not one.

    *source* is the whole upload, in memory or on disk. Beyond the first
    bytes ``detect`` reads, this opens an OLE file's directory (an MSI is an
    OLE container like a ``.doc``) and every ZIP member, one archive level
    down, so a renamed ``setup.exe`` inside ``drawings.zip`` is found.
    ``filename`` is checked against :data:`EXECUTABLE_EXTENSIONS` too.
    """
    if filename and has_executable_extension(filename):
        return f"name:{PurePosixPath(filename.replace(chr(92), '/')).name}"
    if isinstance(source, Path):
        with source.open("rb") as fh:
            return _find_executable(fh)
    return _find_executable(io.BytesIO(source))


def reject_executable(source: bytes | Path, filename: str | None = None) -> None:
    """Raise :class:`FileSignatureMismatch` when *source* is or carries a program."""
    found = find_executable(source, filename)
    if found is not None:
        label = f" ({filename})" if filename else ""
        raise FileSignatureMismatch(
            f"Executable or script content is not allowed{label}: {found}.",
            filename=filename,
            detected=found,
        )


if __name__ == "__main__":
    cases = [
        (b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00", "heic"),
        (b"\x00\x00\x00\x18ftypmif1\x00\x00\x00\x00", "heif"),
        (b"\x00\x00\x00\x18ftypavif\x00\x00\x00\x00", "heif"),
        (b"II*\x00\x08\x00\x00\x00", "tiff"),
        (b"MM\x00*\x00\x00\x00\x08", "tiff"),
        (b"%PDF-1.7\n", "pdf"),
        (b"\x89PNG\r\n\x1a\n", "png"),
        (b"\xff\xd8\xff\xe0", "jpeg"),
        (b"random nonsense", None),
        (b"MZ\x90\x00\x03\x00\x00\x00\x04\x00\x00\x00\xff\xff", "exe"),
        (b"MZ is where the text starts", None),
        (b"MZ\x90\x01\x03\x02\x04\x05\x06\x07\x08\x09\x0b\x0c\x0e\x0f", "exe"),
        (b"#!/bin/sh\nrm -rf ~\n", "shellscript"),
        (b"@ECHO OFF\r\ndel *.*", "batch"),
        (b"\x7fELF\x02\x01\x01\x00", "elf"),
        (b"\xcf\xfa\xed\xfe\x0c\x00\x00\x01", "mach-o"),
        (b"<?xml version='1.0'?><svg/>", "xml"),
    ]
    failures = 0
    for head, expected in cases:
        got = detect(head)
        if got != expected:
            failures += 1
            print(f"FAIL: head={head!r} expected={expected!r} got={got!r}")
        else:
            print(f"ok:   head[:12]={head[:12]!r} -> {got!r}")
    if failures:
        raise SystemExit(f"{failures} failures")
    print("all signature self-tests pass")
