"""Cover plus original pages, merged with pypdf, and checked after merging.

The original pages are copied as they are: no re-rendering, no recompression,
so a stamp or a signature on a scan is the same object in the packet as in the
upload. A rotation the engineer chose is applied as the page's display
rotation, which leaves its content untouched.

After writing, the packet is opened again and checked against the manifest it
was built from: page count, the cover on page one, and every attached page's
size and content fingerprint against its source. A packet that fails the check
is not handed out.
"""

from __future__ import annotations

import hashlib
import io
import json
from dataclasses import dataclass
from typing import Any

from pypdf import PdfReader, PdfWriter


@dataclass(frozen=True)
class SourcePage:
    """One original page to attach: which file, which page (zero-based), how to turn it."""

    file_key: str
    page_index: int
    rotation: int
    page_id: str


class AssemblyError(RuntimeError):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


def _content_fingerprint(page: Any) -> str:
    """A fingerprint of a page's content streams, unaffected by its display rotation."""
    try:
        contents = page.get_contents()
        data = contents.get_data() if contents is not None else b""
    except Exception:  # noqa: BLE001 - an odd stream still gets a size check
        data = b""
    return hashlib.sha256(data).hexdigest()


def _size(page: Any) -> tuple[int, int]:
    box = page.mediabox
    return round(float(box.width)), round(float(box.height))


def assemble(
    cover_pdf: bytes,
    sources: list[SourcePage],
    originals: dict[str, bytes],
    *,
    manifest_extra: dict[str, Any] | None = None,
) -> tuple[bytes, dict[str, Any]]:
    """Merge the cover and the selected pages. Returns the PDF and its manifest."""
    writer = PdfWriter()
    cover = PdfReader(io.BytesIO(cover_pdf))
    if len(cover.pages) != 1:
        raise AssemblyError([f"cover has {len(cover.pages)} pages, expected 1"])
    writer.add_page(cover.pages[0])

    readers: dict[str, PdfReader] = {}
    entries: list[dict[str, Any]] = []
    for position, src in enumerate(sources, start=2):
        reader = readers.get(src.file_key)
        if reader is None:
            reader = PdfReader(io.BytesIO(originals[src.file_key]))
            readers[src.file_key] = reader
        page = reader.pages[src.page_index]
        fingerprint = _content_fingerprint(page)
        size = _size(page)
        source_rotation = int(page.get("/Rotate", 0) or 0) % 360
        added = writer.add_page(page)
        if src.rotation:
            added.rotate(src.rotation)
        entries.append(
            {
                "position": position,
                "page_id": src.page_id,
                "file_key": src.file_key,
                "page_index": src.page_index,
                "rotation": src.rotation,
                "final_rotation": (source_rotation + src.rotation) % 360,
                "fingerprint": fingerprint,
                "size": list(size),
            }
        )

    manifest = {"pages": len(sources) + 1, "attachments": entries, **(manifest_extra or {})}
    writer.add_metadata(
        {
            "/Title": str((manifest_extra or {}).get("title", "Payment request")),
            "/Producer": "PM Project Management",
            "/IskaniaManifest": json.dumps(
                {"pages": manifest["pages"], "ids": [e["page_id"] for e in entries]}, ensure_ascii=True
            ),
        }
    )
    buffer = io.BytesIO()
    writer.write(buffer)
    data = buffer.getvalue()
    problems = verify(data, manifest, cover_text_must_contain=(manifest_extra or {}).get("cover_must_contain", []))
    if problems:
        raise AssemblyError(problems)
    return data, manifest


def verify(data: bytes, manifest: dict[str, Any], *, cover_text_must_contain: list[str] | None = None) -> list[str]:
    """Open a packet again and compare it with the manifest it was built from."""
    problems: list[str] = []
    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception:  # noqa: BLE001
        return ["packet cannot be opened"]
    if len(reader.pages) != manifest["pages"]:
        problems.append(f"packet has {len(reader.pages)} pages, manifest says {manifest['pages']}")
        return problems
    if cover_text_must_contain:
        text = (reader.pages[0].extract_text() or "").replace("\u00a0", " ")
        normalised = " ".join(text.split())
        for needle in cover_text_must_contain:
            if needle and " ".join(needle.replace("\u00a0", " ").split()) not in normalised:
                problems.append("cover does not show an expected value")
                break
    for entry in manifest["attachments"]:
        page = reader.pages[entry["position"] - 1]
        if list(_size(page)) != entry["size"]:
            problems.append(f"page {entry['position']} size differs from its source")
        if _content_fingerprint(page) != entry["fingerprint"]:
            problems.append(f"page {entry['position']} content differs from its source")
        if (int(page.get("/Rotate", 0) or 0) % 360) != entry.get("final_rotation", 0):
            problems.append(f"page {entry['position']} rotation differs from what was chosen")
    return problems


def replace_cover(packet: bytes, new_cover: bytes) -> bytes:
    """A new packet version with only page one replaced (a signed cover scan)."""
    old = PdfReader(io.BytesIO(packet))
    cover = PdfReader(io.BytesIO(new_cover))
    writer = PdfWriter()
    writer.add_page(cover.pages[0])
    for page in old.pages[1:]:
        writer.add_page(page)
    if old.metadata:
        writer.add_metadata({k: str(v) for k, v in old.metadata.items() if isinstance(k, str)})
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


#: The long edge of a photographed page is scaled to at most this many pixels
#: and laid out on the long edge of an A4 page (11.69 in), about 250 dpi.
PHOTO_LONG_EDGE = 2900
A4_LONG_EDGE_IN = 11.69


def image_to_pdf_page(image_bytes: bytes) -> bytes:
    """Wrap a photographed or scanned page (JPEG, PNG, ...) as a one-page PDF of about A4 size.

    The camera's orientation tag is applied first, so a phone photo comes out
    the way it was taken, and a very large photo is scaled down.
    """
    from PIL import Image, ImageOps

    img = Image.open(io.BytesIO(image_bytes))
    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail((PHOTO_LONG_EDGE, PHOTO_LONG_EDGE))
    buffer = io.BytesIO()
    img.save(buffer, format="PDF", resolution=max(img.size) / A4_LONG_EDGE_IN, quality=88)
    return buffer.getvalue()
