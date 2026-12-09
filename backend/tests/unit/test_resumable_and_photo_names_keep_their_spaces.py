"""AUD-125: two upload paths still reduced the name people see.

The single-shot document upload keeps "Протокол от оглед.pdf" as typed and
gives only the copy on disk a safe spelling. The resumable upload stored the
session name through ``sanitize_filename`` ("Протокол_от_оглед.pdf"), and the
document made from it at completion kept that; the photo download offered the
reduced name too.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from tests._pg import transactional_session

NAME = "Протокол от оглед (рев. 2).pdf"


@pytest_asyncio.fixture
async def session() -> AsyncSession:
    async with transactional_session() as s:
        yield s


async def test_a_resumable_session_keeps_the_name_as_uploaded(session) -> None:
    from app.modules.projects.models import Project
    from app.modules.resumable_uploads.service import ResumableUploadService
    from app.modules.users.models import User

    owner = User(
        email=f"o-{uuid.uuid4().hex[:8]}@example.test", hashed_password="x", full_name="Synthetic", role="manager"
    )
    session.add(owner)
    await session.flush()
    project = Project(name="Synthetic", currency="EUR", status="active", owner_id=owner.id)
    session.add(project)
    await session.flush()

    record = await ResumableUploadService(session).create_session(
        project_id=project.id,
        filename=f"C:\\Users\\synthetic\\Desktop\\{NAME}\u202e",
        total_size=10 * 1024 * 1024,
        chunk_size=None,
        category="other",
        sha256=None,
        user_id=str(uuid.uuid4()),
    )

    # The folder path and the bidi control go; the spaces and brackets stay.
    assert record.filename == NAME


async def test_a_photo_downloads_under_the_name_it_was_uploaded_with(tmp_path: Path, monkeypatch) -> None:
    from app.modules.documents import router as documents_router

    blob = tmp_path / "photo.jpg"
    blob.write_bytes(b"\xff\xd8\xff\xe0synthetic")
    photo = SimpleNamespace(project_id=uuid.uuid4(), file_path=str(blob), filename="Оглед на покрива 1.jpg")

    class _Photos:
        async def get_photo(self, _photo_id):
            return photo

    async def _access(*_args, **_kwargs) -> None:
        pass

    monkeypatch.setattr(documents_router, "verify_project_access", _access)
    monkeypatch.setattr(documents_router, "_resolve_photo_blob", lambda *_args: blob)

    response = await documents_router.serve_photo_file(
        uuid.uuid4(), user_id=str(uuid.uuid4()), session=None, service=_Photos()
    )

    disposition = response.headers["content-disposition"]
    assert "%D0%9E%D0%B3%D0%BB%D0%B5%D0%B4%20%D0%BD%D0%B0" in disposition, disposition
    assert "_" not in disposition.split("filename*=")[-1], disposition
