"""Restoring a document version brings its file back (AUD-027).

A revision pointed ``Document.file_path`` at the new file and kept the old
one, but no version row said which file was which. Restoring v1 flipped
``is_current`` on the chain and the download kept serving v2's bytes.
"""

from __future__ import annotations

import io
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from fastapi import HTTPException, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.documents import service as documents_service
from app.modules.documents.service import DocumentService
from app.modules.file_versions.schemas import FileVersionCreate
from app.modules.file_versions.service import FileVersionService
from app.modules.projects.models import Project
from app.modules.users.models import User
from tests._pg import transactional_session

V1 = b"%PDF-1.4\n% version one: the approved drawing\n"
V2 = b"%PDF-1.4\n% version two: the rejected revision\n"


@pytest_asyncio.fixture
async def session() -> AsyncIterator[AsyncSession]:
    async with transactional_session() as s:
        yield s


@pytest_asyncio.fixture
async def project(session: AsyncSession) -> tuple[Project, User]:
    owner = User(email=f"v-{uuid.uuid4().hex[:6]}@example.com", hashed_password="x", full_name="V", role="editor")
    session.add(owner)
    await session.flush()
    row = Project(name="Versions", owner_id=owner.id)
    session.add(row)
    await session.flush()
    return row, owner


@pytest.mark.asyncio
async def test_restoring_v1_serves_v1_again(
    session: AsyncSession, project: tuple[Project, User], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(documents_service, "UPLOAD_BASE", tmp_path)
    proj, owner = project
    docs = DocumentService(session)
    document = await docs.upload_document(
        proj.id, UploadFile(filename="plan.pdf", file=io.BytesIO(V1)), "drawing", str(owner.id)
    )
    await docs.upload_document_revision(
        document.id, UploadFile(filename="plan.pdf", file=io.BytesIO(V2)), str(owner.id)
    )
    assert Path(document.file_path).read_bytes() == V2

    versions = FileVersionService(session)
    chain = await versions.list_for_file(file_id=str(document.id), file_kind="document")
    assert sorted(v.version_number for v in chain) == [1, 2]
    first = min(chain, key=lambda v: v.version_number)
    assert first.storage_path and Path(first.storage_path).read_bytes() == V1

    await versions.restore_version(first.id, actor_id=owner.id)
    await session.refresh(document)
    assert Path(document.file_path).read_bytes() == V1
    assert document.file_size == len(V1)


@pytest.mark.asyncio
async def test_a_version_whose_file_was_never_kept_is_refused(
    session: AsyncSession, project: tuple[Project, User]
) -> None:
    proj, _ = project
    versions = FileVersionService(session)
    payload = FileVersionCreate(
        project_id=proj.id, file_kind="document", file_id=str(uuid.uuid4()), canonical_name="old.pdf"
    )
    v1 = await versions.register_new_version(payload, uploaded_by_id=None)  # a row from before storage_path
    v2 = await versions.register_new_version(payload, uploaded_by_id=None, storage_path=None)
    with pytest.raises(HTTPException) as refused:
        await versions.restore_version(v1.id, actor_id=None)
    assert refused.value.status_code == 409
    await session.refresh(v2)
    assert v2.is_current and not v1.is_current


@pytest.mark.asyncio
async def test_a_kept_path_outside_the_upload_roots_is_refused(
    session: AsyncSession, project: tuple[Project, User], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(documents_service, "UPLOAD_BASE", tmp_path / "uploads")
    proj, _ = project
    versions = FileVersionService(session)
    payload = FileVersionCreate(
        project_id=proj.id, file_kind="document", file_id=str(uuid.uuid4()), canonical_name="x.pdf"
    )
    v1 = await versions.register_new_version(payload, uploaded_by_id=None, storage_path="/etc/passwd")
    await versions.register_new_version(payload, uploaded_by_id=None)
    with pytest.raises(HTTPException) as refused:
        await versions.restore_version(v1.id, actor_id=None)
    assert refused.value.status_code == 409


def test_a_client_cannot_name_the_storage_path() -> None:
    assert "storage_path" not in FileVersionCreate.model_fields
