"""The construction-control demo seed signed records in strangers' names.

Its inspector and approver were the first editor and the first manager of the
whole installation by email address, whoever they were: demo inspections, hold
gates and as-built records named accounts that had nothing to do with the
project. Which accounts depended on how addresses sorted, which is why
``tests/pg/test_quality_concept_seed_on_pg.py`` failed in some CI shards (an
outsider's id on ``HoldGate.created_by``). Only the project's owner and the
members of its teams are eligible now.
"""

from __future__ import annotations

import uuid

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.construction_control.seed import _actors
from app.modules.projects.models import Project
from app.modules.teams.models import Team, TeamMembership
from app.modules.users.models import User
from tests._pg import transactional_session


@pytest_asyncio.fixture
async def session() -> AsyncSession:
    async with transactional_session() as s:
        yield s


async def _user(session: AsyncSession, role: str, local_part: str) -> uuid.UUID:
    uid = uuid.uuid4()
    session.add(
        User(
            id=uid,
            email=f"{local_part}-{uid.hex[:8]}@example.test",
            hashed_password="synthetic",
            full_name=f"Synthetic {role}",
            role=role,
            is_active=True,
        )
    )
    await session.flush()
    return uid


async def _project(session: AsyncSession, owner: uuid.UUID) -> uuid.UUID:
    pid = uuid.uuid4()
    session.add(Project(id=pid, name="Synthetic", currency="EUR", status="active", owner_id=owner))
    await session.flush()
    return pid


async def _on_team(session: AsyncSession, pid: uuid.UUID, user_id: uuid.UUID) -> None:
    team = Team(project_id=pid, name=f"Team {uuid.uuid4().hex[:4]}")
    session.add(team)
    await session.flush()
    session.add(TeamMembership(team_id=team.id, user_id=user_id))
    await session.flush()


async def test_an_account_off_the_project_is_never_the_inspector_or_approver(session) -> None:
    owner = await _user(session, "manager", "owner")
    # Sort first by address, as the outsider did in the failing shards.
    outsider_editor = await _user(session, "editor", "aaa-outsider")
    outsider_manager = await _user(session, "manager", "aaa-outsider")
    colleague = await _user(session, "editor", "zzz-colleague")
    pid = await _project(session, owner)
    await _on_team(session, pid, colleague)

    inspector, approver = await _actors(session, pid, owner)

    assert inspector == str(colleague)
    assert approver == str(owner), "no manager on the team: the owner approves"
    assert {inspector, approver}.isdisjoint({str(outsider_editor), str(outsider_manager)})


async def test_a_project_with_only_its_owner_is_signed_by_the_owner(session) -> None:
    owner = await _user(session, "manager", "owner")
    await _user(session, "editor", "aaa-outsider")
    pid = await _project(session, owner)

    assert await _actors(session, pid, owner) == (str(owner), str(owner))
