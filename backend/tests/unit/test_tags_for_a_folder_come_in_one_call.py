"""AUD-091: the file list fetched each visible row's tags with its own request.

``/file-tags/by-files/`` answers many files of any kinds at once, keyed
``"<kind>:<file_id>"``; the frontend sends one call per hundred rows.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.file_tags.models import FileTag, FileTagAssignment
from app.modules.file_tags.service import tags_for_files
from app.modules.projects.models import Project
from app.modules.users.models import User
from tests._pg import transactional_session


@pytest_asyncio.fixture
async def session() -> AsyncSession:
    async with transactional_session() as s:
        yield s


async def _project(session: AsyncSession) -> uuid.UUID:
    owner = User(
        email=f"o-{uuid.uuid4().hex[:8]}@example.test", hashed_password="x", full_name="Synthetic", role="manager"
    )
    session.add(owner)
    await session.flush()
    project = Project(name="Synthetic", currency="EUR", status="active", owner_id=owner.id)
    session.add(project)
    await session.flush()
    return project.id


async def test_files_of_several_kinds_are_answered_together(session) -> None:
    pid = await _project(session)
    urgent = FileTag(project_id=pid, name="urgent", display_name="Спешно")
    session.add(urgent)
    await session.flush()
    for kind, file_id in (("document", "d1"), ("photo", "p1")):
        session.add(FileTagAssignment(tag_id=urgent.id, file_kind=kind, file_id=file_id, assigned_at=datetime.now(UTC)))
    await session.flush()

    answer = await tags_for_files(session, pid, [("document", "d1"), ("photo", "p1"), ("document", "d2")])

    assert {k: [t.name for t in v] for k, v in answer.items()} == {
        "document:d1": ["urgent"],
        "photo:p1": ["urgent"],
        "document:d2": [],
    }
    assert answer["document:d1"][0].assignment_count == 2


@pytest.mark.parametrize("files", ["document", "document:", ":d1", ",".join(f"document:d{i}" for i in range(101))])
async def test_a_malformed_or_oversized_request_is_refused(monkeypatch, files: str) -> None:
    from app.modules.file_tags import router as tags_router

    async def _access(*_args, **_kwargs) -> None:
        pass

    monkeypatch.setattr(tags_router, "verify_project_access", _access)
    with pytest.raises(HTTPException) as refused:
        await tags_router.list_tags_for_files(
            session=SimpleNamespace(), user_id=str(uuid.uuid4()), project_id=uuid.uuid4(), files=files, _=None
        )
    assert refused.value.status_code == 422
