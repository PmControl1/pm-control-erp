"""Three read/write routes that answered the wrong caller (AUD-021, AUD-071, AUD-108).

- ``GET /sidebar/badges/`` counted open tasks, RFIs and safety items for any
  ``project_id``, member or not.
- ``/partner-pack/applied``, ``/apply-preview/{slug}``, ``/by-slug/{slug}``
  and ``/onboarding-script`` (and their ``/packs/*`` aliases) answered
  without a session.
- ``POST /erp-chat/vector/reindex/`` let any signed-in user re-encode, or
  purge, every project's chat history.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.partner_pack.router import alias_router
from app.core.partner_pack.router import router as partner_pack_router
from app.core.sidebar_badges_router import sidebar_badges
from app.dependencies import get_current_user_payload
from app.modules.projects.models import Project
from app.modules.tasks.models import Task
from app.modules.users.models import User
from tests._pg import transactional_session


@pytest_asyncio.fixture
async def session() -> AsyncIterator[AsyncSession]:
    async with transactional_session() as s:
        yield s


async def _user(session: AsyncSession, name: str) -> User:
    user = User(email=f"{name}-{uuid.uuid4().hex[:6]}@example.com", hashed_password="x", full_name=name, role="editor")
    session.add(user)
    await session.flush()
    return user


@pytest.mark.asyncio
async def test_badges_count_only_a_project_the_caller_can_open(session: AsyncSession) -> None:
    owner, outsider = await _user(session, "owner"), await _user(session, "outsider")
    project = Project(name="Site", owner_id=owner.id)
    session.add(project)
    await session.flush()
    session.add(
        Task(project_id=project.id, title="Pour slab", task_type="task", status="open", created_by=str(owner.id))
    )
    await session.flush()

    counts = await sidebar_badges(session=session, project_id=project.id, user_id=str(owner.id))
    assert counts.tasks_open == 1

    with pytest.raises(HTTPException) as denied:
        await sidebar_badges(session=session, project_id=project.id, user_id=str(outsider.id))
    assert denied.value.status_code == 404


@pytest.mark.parametrize("prefix", ["/api/v1/partner-pack", "/api/v1/packs"])
@pytest.mark.parametrize("path", ["/applied", "/apply-preview/bg", "/by-slug/bg", "/onboarding-script"])
def test_pack_inspection_needs_a_session(prefix: str, path: str) -> None:
    app = FastAPI()
    app.include_router(partner_pack_router)
    app.include_router(alias_router)
    assert TestClient(app).get(prefix + path).status_code == 401


def test_the_pack_logo_stays_public_for_the_login_page() -> None:
    app = FastAPI()
    app.include_router(partner_pack_router)
    assert TestClient(app).get("/api/v1/partner-pack/logo").status_code != 401


def test_reindexing_chat_history_is_for_managers() -> None:
    from app.modules.erp_chat.permissions import register_erp_chat_permissions
    from app.modules.erp_chat.router import router as erp_chat_router

    register_erp_chat_permissions()
    app = FastAPI()
    app.include_router(erp_chat_router, prefix="/api/v1/erp-chat")
    app.dependency_overrides[get_current_user_payload] = lambda: {
        "sub": str(uuid.uuid4()),
        "role": "editor",
        "permissions": [],
    }
    response = TestClient(app).post("/api/v1/erp-chat/vector/reindex/?purge_first=true")
    assert response.status_code == 403
    assert "erp_chat.admin" in response.json()["detail"]
