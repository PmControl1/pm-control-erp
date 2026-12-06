"""A PATCH can't move a project to another market (AUD-049).

New projects are pinned to Bulgaria/EUR, but the update took any country,
region, currency or site-address country, so a Bulgarian project could become
German and its BOQs and contracts follow (19% MwSt, VOB/B).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.modules.projects import router as projects_router
from app.modules.projects.models import Project
from app.modules.projects.schemas import ProjectUpdate
from app.modules.projects.service import ProjectService
from app.modules.users.models import User
from tests._pg import transactional_session


@pytest_asyncio.fixture
async def session() -> AsyncIterator[AsyncSession]:
    async with transactional_session() as s:
        yield s


async def _project(session: AsyncSession, **market: Any) -> tuple[Project, User]:
    owner = User(email=f"o-{uuid.uuid4().hex[:6]}@example.com", hashed_password="x", full_name="O", role="editor")
    session.add(owner)
    await session.flush()
    fields = {"country_code": "BG", "region": "BG", "currency": "EUR", "address": {"country": "BG"}, **market}
    project = Project(name="Site", owner_id=owner.id, **fields)
    session.add(project)
    await session.flush()
    return project, owner


async def _patch(session: AsyncSession, project: Project, owner: User, **changes: Any) -> Any:
    return await projects_router.update_project(
        project_id=project.id,
        data=ProjectUpdate(**changes),
        user_id=str(owner.id),
        payload={"sub": str(owner.id), "role": "editor"},
        service=ProjectService(session, get_settings()),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "changes",
    [
        {"country_code": "DE"},
        {"region": "DACH"},
        {"currency": "USD"},
        {"address": {"country": "Germany", "city": "Berlin"}},
    ],
)
async def test_a_bulgarian_project_cant_be_moved_abroad(session: AsyncSession, changes: dict[str, Any]) -> None:
    project, owner = await _project(session)
    with pytest.raises(HTTPException) as refused:
        await _patch(session, project, owner, **changes)
    assert refused.value.status_code == 422
    assert project.country_code == "BG" and project.currency == "EUR"


@pytest.mark.asyncio
async def test_ordinary_edits_and_bulgarian_values_still_save(session: AsyncSession) -> None:
    project, owner = await _project(session)
    saved = await _patch(session, project, owner, name="Renamed", country_code="bg", address={"country": "България"})
    assert saved.name == "Renamed"


@pytest.mark.asyncio
async def test_a_historical_record_keeps_its_own_market_and_may_come_home(session: AsyncSession) -> None:
    project, owner = await _project(
        session, country_code="DE", region="DACH", currency="EUR", address={"country": "DE"}
    )
    await _patch(session, project, owner, country_code="DE", description="still German")
    await _patch(session, project, owner, country_code="BG")
    with pytest.raises(HTTPException):
        await _patch(session, project, owner, country_code="AT")
