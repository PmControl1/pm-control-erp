"""Original PDFs in, working images out. The originals are never changed.

Every page gets a stable id, ``f{file}p{page}`` with both counted from one, the
way an engineer reads them. Working copies are colour JPEGs rendered from the
original; a rotation the reading suggested is applied to the copy only. Wide
pages (acts with many columns) also get overlapping detail crops, each labelled
with its row and column, so small print can be read without losing the page it
belongs to.

All rendering goes through :mod:`app.core.pdf_reader`, the one PDF engine the
backend uses.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image

from app.core.pdf_reader import PdfReaderError, open_pdf

#: Long edge of the image sent for reading. Below the provider's per-image
#: limit for requests with many images, and enough for a scanned A4 page.
READ_LONG_EDGE = 1800
#: Long edge of the review preview in the browser.
PREVIEW_LONG_EDGE = 1600
#: Long edge of an attachment thumbnail.
THUMB_LONG_EDGE = 260
#: A page wider than this (width / height) gets detail crops.
WIDE_RATIO = 1.25
#: Render resolution before downscaling.
RENDER_DPI = 200
JPEG_QUALITY = 85


class PdfRejected(ValueError):
    """An upload that cannot be processed, with a code the screen translates."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class PdfInfo:
    page_count: int
    sizes: list[tuple[float, float]]
    text_chars: list[int]


def page_id(file_index: int, page_index: int) -> str:
    """The id of a page: file and page both counted from one."""
    return f"f{file_index}p{page_index}"


def inspect_pdf(data: bytes) -> PdfInfo:
    """Check that the bytes are a readable, unencrypted PDF and describe its pages."""
    if not data.startswith(b"%PDF-") and b"%PDF-" not in data[:1024]:
        raise PdfRejected("not_pdf", "The file is not a PDF")
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            # An owner password alone (printing restrictions) still opens
            # with the empty user password; anything else is locked.
            try:
                ok = reader.decrypt("")
            except Exception:  # noqa: BLE001
                ok = 0
            if not ok:
                raise PdfRejected("encrypted", "The PDF is password protected")
    except PdfRejected:
        raise
    except Exception as exc:  # noqa: BLE001 - any parser failure means unreadable
        raise PdfRejected("unreadable", "The PDF could not be read") from exc

    try:
        with open_pdf(data) as doc:
            count = doc.page_count
            if count < 1:
                raise PdfRejected("empty", "The PDF has no pages")
            sizes: list[tuple[float, float]] = []
            chars: list[int] = []
            for page in doc:
                sizes.append((float(page.width), float(page.height)))
                try:
                    chars.append(len(page.text().strip()))
                except Exception:  # noqa: BLE001 - text is a clue, not a requirement
                    chars.append(0)
    except PdfReaderError as exc:
        message = str(exc).lower()
        if "password" in message:
            raise PdfRejected("encrypted", "The PDF is password protected") from exc
        raise PdfRejected("unreadable", "The PDF could not be read") from exc
    return PdfInfo(page_count=count, sizes=sizes, text_chars=chars)


def render_page(data: bytes, index: int, *, dpi: int = RENDER_DPI) -> Image.Image:
    """Render one page (zero-based) in colour, with its own /Rotate applied."""
    with open_pdf(data) as doc:
        page = doc[index]
        try:
            rendered = page.render(dpi=dpi)
        finally:
            page.close()
    return rendered.pil()


def embedded_text(data: bytes, index: int, limit: int = 4000) -> str:
    """The page's text layer, when it has one. A clue for reading, never authoritative."""
    try:
        with open_pdf(data) as doc:
            page = doc[index]
            try:
                text = page.text()
            finally:
                page.close()
    except Exception:  # noqa: BLE001
        return ""
    text = " ".join(text.split())
    return text[:limit]


def fit(image: Image.Image, long_edge: int) -> Image.Image:
    """Downscale so the longer side is at most ``long_edge``. Never upscales."""
    width, height = image.size
    scale = long_edge / max(width, height)
    if scale >= 1:
        return image
    return image.resize((max(1, round(width * scale)), max(1, round(height * scale))), Image.Resampling.LANCZOS)


def rotate(image: Image.Image, degrees: int) -> Image.Image:
    """Rotate clockwise by a multiple of 90 degrees (a copy; the original is untouched)."""
    degrees %= 360
    if degrees == 0:
        return image
    return image.rotate(-degrees, expand=True)


def to_jpeg(image: Image.Image, *, quality: int = JPEG_QUALITY) -> bytes:
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=quality, optimize=False)
    return buffer.getvalue()


def is_wide(image: Image.Image) -> bool:
    width, height = image.size
    return width / max(height, 1) > WIDE_RATIO


def detail_crops(
    image: Image.Image, *, rows: int = 2, cols: int = 2, overlap: float = 0.12
) -> list[tuple[str, Image.Image]]:
    """Overlapping tiles of a wide page, labelled ``row r of R, column c of C``."""
    width, height = image.size
    tile_w, tile_h = width / cols, height / rows
    pad_w, pad_h = tile_w * overlap, tile_h * overlap
    crops: list[tuple[str, Image.Image]] = []
    for r in range(rows):
        for c in range(cols):
            box = (
                max(0, int(c * tile_w - pad_w)),
                max(0, int(r * tile_h - pad_h)),
                min(width, int((c + 1) * tile_w + pad_w)),
                min(height, int((r + 1) * tile_h + pad_h)),
            )
            crops.append((f"row {r + 1} of {rows}, column {c + 1} of {cols}", image.crop(box)))
    return crops
