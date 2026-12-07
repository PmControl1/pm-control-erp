# DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
# Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
"""Uploads are bounded, and the big ones never sit in memory whole (AUD-031).

The document store streamed an upload to disk and then read all of it back,
up to 500 MB per request; a resumable completion read the assembled file into
memory and handed that to the store, which read it again. The AI photo and
file estimates, the DWG drawing uploads and the takeoff CAD endpoints read
whatever arrived, with no limit at all, although the AI module had declared
limits it never checked.

Memory is measured with ``tracemalloc``: an upload copied into memory shows
up as an allocation at least its own size.
"""

from __future__ import annotations

import io
import tracemalloc
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException, Response, UploadFile

MiB = 1024 * 1024


async def _peak_during(action: Callable[[], Awaitable[Any]]) -> tuple[Any, int]:
    """Run ``action`` and return its result with the peak memory it allocated."""
    tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        result = await action()
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return result, peak


def _upload(name: str, content: bytes) -> UploadFile:
    return UploadFile(filename=name, file=io.BytesIO(content))


# ── Kept on disk, not in memory ──────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_document_upload_is_not_read_into_memory(tmp_path: Path) -> None:
    from app.modules.documents import service as documents_service
    from app.modules.documents.service import DocumentService

    size = 24 * MiB
    upload = _upload("survey.bin", b"\x00" * size)
    service = DocumentService(AsyncMock())
    service.repo = AsyncMock()
    service.repo.create = AsyncMock(side_effect=lambda doc: doc)

    with (
        patch.object(documents_service, "UPLOAD_BASE", tmp_path),
        patch.object(documents_service, "record_activity", new=AsyncMock()),
        patch.object(documents_service, "_register_version_safely", new=AsyncMock()),
    ):
        document, peak = await _peak_during(
            lambda: service.upload_document(uuid.uuid4(), upload, "other", "user-1"),
        )

    assert document.file_size == size
    assert Path(document.file_path).stat().st_size == size
    assert peak < 8 * MiB, f"the upload allocated {peak // MiB} MB"


@pytest.mark.asyncio
async def test_a_resumable_completion_hands_over_the_file_not_a_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.resumable_uploads.service import ResumableUploadService

    monkeypatch.setenv("OE_CLI_DATA_DIR", str(tmp_path))
    chunk = 8 * MiB
    service = ResumableUploadService(session=object())
    service.repo = SimpleNamespace(add=AsyncMock(side_effect=lambda r: r), save=AsyncMock(side_effect=lambda r: r))
    record = await service.create_session(
        project_id=uuid.uuid4(),
        filename="tower.ifc",
        total_size=2 * chunk,
        chunk_size=chunk,
        category="drawing",
        sha256=None,
        user_id="u",
    )
    record.id = uuid.uuid4()
    for index in range(2):
        await service.accept_chunk(record, index, b"\x01" * chunk)

    received = 0

    async def streaming_store(_project_id: Any, file: UploadFile, _category: str, _user: str) -> Any:
        nonlocal received
        while piece := await file.read(MiB):
            received += len(piece)
        return SimpleNamespace(id=uuid.uuid4(), file_path="/stored/tower.ifc")

    store = SimpleNamespace(upload_document=streaming_store)
    record, peak = await _peak_during(lambda: service.complete_session(record, document_service=store, user_id="u"))

    assert record.status == "complete"
    assert received == 2 * chunk
    assert peak < 6 * MiB, f"completion allocated {peak // MiB} MB"


# ── Refused past a limit ─────────────────────────────────────────────────────

_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * (2 * MiB)


@pytest.mark.asyncio
async def test_the_photo_estimate_refuses_an_image_past_its_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.modules.ai import router as ai_router

    monkeypatch.setattr(ai_router, "MAX_PHOTO_SIZE", 1 * MiB)
    upload = UploadFile(filename="site.png", file=io.BytesIO(_PNG), headers={"content-type": "image/png"})

    with pytest.raises(HTTPException) as refused:
        await ai_router.photo_estimate(
            user_id="u",
            response=Response(),
            file=upload,
            location="",
            currency="",
            standard="",
            project_id=None,
            content_length=None,
            remaining=5,
            service=AsyncMock(),
        )

    assert refused.value.status_code == 413
    assert refused.value.detail == "Image too large (max 1 MB)."


@pytest.mark.asyncio
async def test_the_photo_category_suggestion_refuses_an_image_past_its_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.modules.ai import router as ai_router

    monkeypatch.setattr(ai_router, "MAX_PHOTO_SIZE", 1 * MiB)
    upload = UploadFile(filename="site.png", file=io.BytesIO(_PNG), headers={"content-type": "image/png"})

    with pytest.raises(HTTPException) as refused:
        await ai_router.photo_category_suggest(
            user_id="u",
            response=Response(),
            file=upload,
            caption="",
            tags="",
            _remaining=5,
            service=AsyncMock(),
        )

    assert refused.value.status_code == 413


@pytest.mark.asyncio
async def test_the_file_estimate_refuses_a_file_past_its_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.modules.ai import router as ai_router

    monkeypatch.setattr(ai_router, "MAX_FILE_SIZE", 1 * MiB)
    upload = _upload("bill.csv", b"code,qty\n" * (300 * 1024))

    with pytest.raises(HTTPException) as refused:
        await ai_router.file_estimate(
            user_id="u",
            response=Response(),
            file=upload,
            location="",
            currency="",
            standard="",
            project_id=None,
            content_length=None,
            remaining=5,
            service=AsyncMock(),
        )

    assert refused.value.status_code == 413


_DXF_HEAD = b"  0\r\nSECTION\r\n  2\r\nHEADER\r\n"


@pytest.mark.asyncio
@pytest.mark.parametrize("endpoint", ["cad_extract", "cad_columns"])
async def test_the_takeoff_cad_endpoints_refuse_a_file_past_their_limit(
    endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.takeoff import router as takeoff_router

    monkeypatch.setattr(takeoff_router, "MAX_CAD_SIZE", 1 * MiB)
    upload = _upload("plan.dxf", _DXF_HEAD + b"999\r\npadding\r\n" * (200 * 1024))

    with pytest.raises(HTTPException) as refused:
        await getattr(takeoff_router, endpoint)(file=upload)

    assert refused.value.status_code == 413


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["upload_drawing", "upload_revision"])
async def test_a_drawing_past_the_limit_is_refused_and_leaves_nothing(
    path: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.dwg_takeoff import service as dwg_service
    from app.modules.dwg_takeoff.service import DwgTakeoffService

    monkeypatch.setattr(dwg_service, "MAX_DRAWING_SIZE", 1 * MiB, raising=False)
    monkeypatch.setattr(dwg_service, "_dwg_data_base", lambda: str(tmp_path))
    service = DwgTakeoffService(AsyncMock())
    service.drawing_repo = AsyncMock()
    service.drawing_repo.get_by_id.return_value = SimpleNamespace(id=uuid.uuid4(), project_id=uuid.uuid4())
    upload = _upload("plan.dxf", _DXF_HEAD + b"999\r\npadding\r\n" * (200 * 1024))

    send = getattr(service, path)
    with pytest.raises(HTTPException) as refused:
        await send(uuid.uuid4(), upload, "u")

    assert refused.value.status_code == 413
    assert refused.value.detail == "Drawing too large (max 1 MB)."
    assert list((tmp_path / "dwg_uploads").iterdir()) == []
    service.drawing_repo.create.assert_not_called()
