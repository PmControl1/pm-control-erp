"""CONNECTOR_SYNC_ENABLED=false imports nothing, against a real database (T01).

The staging override switches connector sync off, because a staging copy holds
the office's registered sources. Here a watched folder holds two new files: with
the switch off the sync is refused and no Document row or sync record appears;
with it on, the same source imports both files.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import app.core.outbound as outbound
from app.core.outbound import ConnectorSyncDisabledError
from app.modules.connectors.service import ConnectorService
from app.modules.documents.models import Document
from app.modules.projects.models import Project
from app.modules.users.models import User
from tests._pg import transactional_session


@pytest_asyncio.fixture
async def session() -> AsyncSession:
    async with transactional_session() as s:
        yield s


@pytest.fixture(autouse=True)
def _watch_base(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OE_CONNECTORS_BASE_DIR", str(tmp_path))


def _switch(monkeypatch: pytest.MonkeyPatch, *, on: bool) -> None:
    stub = SimpleNamespace(model_calls_enabled=True, connector_sync_enabled=on)
    monkeypatch.setattr(outbound, "get_settings", lambda: stub)


async def _source_with_two_files(session: AsyncSession, folder: Path):
    user = User(
        email=f"switch-{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="x",
        full_name="Switch",
        role="admin",
    )
    session.add(user)
    await session.flush()
    project = Project(name=f"Switch {uuid.uuid4().hex[:6]}", owner_id=user.id)
    session.add(project)
    await session.flush()
    (folder / "protocol-1.txt").write_text("Synthetic protocol one.")
    (folder / "protocol-2.txt").write_text("Synthetic protocol two.")
    source = await ConnectorService(session).create_source(
        project_id=project.id, name="Synthetic drop", root_path=str(folder), created_by=str(user.id)
    )
    return user, project, source


async def _documents(session: AsyncSession, project_id: uuid.UUID) -> list[Document]:
    rows = await session.execute(select(Document).where(Document.project_id == project_id))
    return list(rows.scalars().all())


@pytest.mark.asyncio
async def test_a_switched_off_sync_imports_nothing(
    session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    user, project, source = await _source_with_two_files(session, tmp_path)
    _switch(monkeypatch, on=False)

    with pytest.raises(ConnectorSyncDisabledError):
        await ConnectorService(session).sync_source(source, user_id=str(user.id))

    assert await _documents(session, project.id) == []
    assert source.last_synced_at is None


@pytest.mark.asyncio
async def test_the_same_source_imports_both_files_when_switched_on(
    session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    user, project, source = await _source_with_two_files(session, tmp_path)
    _switch(monkeypatch, on=True)

    result = await ConnectorService(session).sync_source(source, user_id=str(user.id))

    assert result["created"] == 2
    assert len(await _documents(session, project.id)) == 2
    assert source.last_synced_at is not None
