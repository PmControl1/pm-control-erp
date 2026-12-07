# DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
# Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
"""A resumable upload promises only what the document store will keep.

AUD-028: a session could declare 10 GiB while the store it hands the file to
keeps 500 MB, and the size columns are 32-bit. A 600 MB upload sent every
chunk and was refused at the end; one past 2 GiB failed opening the session.

AUD-030: a completion that failed saved ``failed`` and then raised, so the
request's rollback put the session back to ``in progress`` while the chunks
were swept from disk. And the status of a session was shown to any project
member, including one kept out of the folder it was uploading into.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from app.modules.documents.service import MAX_FILE_SIZE as DOCUMENT_MAX_FILE_SIZE
from app.modules.resumable_uploads import chunk_store
from app.modules.resumable_uploads.models import ResumableUploadSession
from app.modules.resumable_uploads.schemas import MAX_TOTAL_SIZE, MIN_CHUNK_SIZE, CreateSessionRequest
from app.modules.resumable_uploads.service import ResumableUploadService

MiB = 1024 * 1024


@pytest.fixture(autouse=True)
def _chunks_in_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OE_CLI_DATA_DIR", str(tmp_path))


class _Repo:
    def __init__(self) -> None:
        self.rows: dict[uuid.UUID, ResumableUploadSession] = {}

    async def add(self, record: ResumableUploadSession) -> ResumableUploadSession:
        record.id = record.id or uuid.uuid4()
        record.created_at = record.created_at or datetime.now(UTC)
        self.rows[record.id] = record
        return record

    async def save(self, record: ResumableUploadSession) -> ResumableUploadSession:
        return record


class _RequestSession:
    """Behaves like the request's session where the finding lives.

    It remembers the status as last committed, and ``rollback`` puts it back,
    which is what ``get_session`` does when a handler raises.
    """

    def __init__(self) -> None:
        self.record: ResumableUploadSession | None = None
        self.committed_status: str | None = None

    def track(self, record: ResumableUploadSession) -> None:
        """The session row as an earlier request committed it."""
        self.record = record
        self.committed_status = record.status

    async def commit(self) -> None:
        assert self.record is not None
        self.committed_status = self.record.status

    async def rollback(self) -> None:
        assert self.record is not None
        self.record.status = self.committed_status

    async def refresh(self, _record: Any) -> None:
        return None


def _service() -> tuple[ResumableUploadService, _RequestSession]:
    session = _RequestSession()
    service = ResumableUploadService(session)
    service.repo = _Repo()  # type: ignore[assignment]
    return service, session


async def _fully_sent_session(
    service: ResumableUploadService,
    session: _RequestSession,
    *,
    data: bytes,
    sha256: str | None = None,
) -> ResumableUploadSession:
    record = await service.create_session(
        project_id=uuid.uuid4(),
        filename="model.ifc",
        total_size=len(data),
        chunk_size=MIN_CHUNK_SIZE,
        category="drawing",
        sha256=sha256,
        user_id=str(uuid.uuid4()),
    )
    for index in range(record.total_chunks):
        part = data[index * MIN_CHUNK_SIZE : (index + 1) * MIN_CHUNK_SIZE]
        await service.accept_chunk(record, index, part)
    session.track(record)
    return record


# ── AUD-028 ──────────────────────────────────────────────────────────────────


def test_a_session_may_declare_what_the_store_keeps_and_no_more() -> None:
    assert MAX_TOTAL_SIZE == DOCUMENT_MAX_FILE_SIZE
    # The size columns are 32-bit integers.
    assert MAX_TOTAL_SIZE < 2**31


@pytest.mark.asyncio
@pytest.mark.parametrize("declared", [DOCUMENT_MAX_FILE_SIZE + 1, 600 * MiB, 3 * 1024 * MiB])
async def test_a_file_the_store_would_refuse_is_refused_before_it_is_sent(declared: int) -> None:
    service, _ = _service()

    with pytest.raises(HTTPException) as refused:
        await service.create_session(
            project_id=uuid.uuid4(),
            filename="scan.e57",
            total_size=declared,
            chunk_size=8 * MiB,
            category="other",
            sha256=None,
            user_id="u",
        )

    assert refused.value.status_code == 413
    assert refused.value.detail == "File too large (max 500 MB)."


def test_the_request_reaches_the_service_that_names_the_limit() -> None:
    """Past the limit the schema stays silent and the service answers 413 with
    the limit in megabytes, not a validation error quoting a byte count."""
    request = CreateSessionRequest(project_id=uuid.uuid4(), filename="scan.e57", total_size=20 * 1024 * MiB)
    assert request.total_size == 20 * 1024 * MiB


# ── AUD-030: a failure stays a failure ───────────────────────────────────────


@pytest.mark.asyncio
async def test_a_completion_that_fails_its_check_stays_failed() -> None:
    service, session = _service()
    data = bytes(range(256)) * 1100  # two chunks
    record = await _fully_sent_session(service, session, data=data, sha256=hashlib.sha256(b"other").hexdigest())

    with pytest.raises(HTTPException) as refused:
        await service.complete_session(record, document_service=AsyncMock(), user_id="u")
    await session.rollback()  # what the request does with the error

    assert refused.value.status_code == 400
    assert record.status == "failed"
    assert chunk_store.missing_chunk_files(record.id, record.total_chunks) == [0, 1]
    # Nothing to resend: a failed session is over, and says so.
    assert service.missing(record) == []


@pytest.mark.asyncio
async def test_a_completion_the_store_refuses_stays_failed() -> None:
    service, session = _service()
    record = await _fully_sent_session(service, session, data=b"MZ" + b"\x00" * 300_000)

    store = SimpleNamespace(
        upload_document=AsyncMock(side_effect=HTTPException(status_code=400, detail="Executable content")),
    )
    with pytest.raises(HTTPException):
        await service.complete_session(record, document_service=store, user_id="u")
    await session.rollback()

    assert record.status == "failed"
    assert chunk_store.missing_chunk_files(record.id, record.total_chunks) == [0, 1]


# ── AUD-030: status follows the folder grants ────────────────────────────────


def _record(category: str) -> ResumableUploadSession:
    return ResumableUploadSession(
        id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        filename="Restricted contract draft.pdf",
        category=category,
        total_size=400_000,
        chunk_size=MIN_CHUNK_SIZE,
        total_chunks=2,
        received_chunks=[],
        status="in_progress",
        created_by="someone",
        created_at=datetime.now(UTC),
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


async def _status_as(role: str | None, record: ResumableUploadSession) -> Any:
    from app.modules.resumable_uploads import router

    service = SimpleNamespace(get_session=AsyncMock(return_value=record), missing=lambda _r: [0, 1])
    with (
        patch.object(router, "verify_project_access", new=AsyncMock(return_value=None)),
        patch(
            "app.modules.documents.folder_permissions_service.folder_access_for",
            new=AsyncMock(return_value=role),
        ),
    ):
        return await router.get_session_status(
            session=AsyncMock(),
            session_id=record.id,
            user_id=str(uuid.uuid4()),
            _perm=None,
            service=service,
        )


@pytest.mark.asyncio
async def test_a_member_kept_out_of_the_folder_cannot_watch_its_upload() -> None:
    with pytest.raises(HTTPException) as hidden:
        await _status_as(None, _record("contract"))
    assert hidden.value.status_code == 404


@pytest.mark.asyncio
async def test_a_member_who_can_read_the_folder_sees_the_upload() -> None:
    shown = await _status_as("viewer", _record("contract"))
    assert shown.filename == "Restricted contract draft.pdf"
    assert shown.missing_chunks == [0, 1]
