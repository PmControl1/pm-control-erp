"""The cross-collection search shows an assistant conversation to its author only.

``GET /search/`` fenced vector hits by project alone, and kept every hit with
no project. Chat messages are indexed with the project of their conversation,
which is optional, so a private conversation held outside any project passed
the fence for every signed-in user, its first 120 characters in the hit. A
conversation inside a project reached everyone on that project, and an
administrator's unrestricted fence reached all of them.

The same "no project means nobody to ask" rule let through hits from any other
collection whose indexer could not resolve a project, such as a BIM element
indexed without its model loaded.

The vector store is stood in by points that already hold two of Alice's
messages, one outside any project and one inside hers, and one BIM element
with no project. Alice, Bob, an administrator and an anonymous reader ask.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.vector_index import COLLECTION_BIM_ELEMENTS, COLLECTION_CHAT, VectorHit
from app.modules.erp_chat.models import ChatMessage, ChatSession
from app.modules.projects.models import Project
from app.modules.users.models import User
from tests._pg import transactional_session

# Text the SQL track cannot match, so every hit in the answer came from the vector store.
_QUERY = "zzchatvectoronly"


class _SharedSession:
    """Hand the code under test the test's transaction instead of a fresh session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def __aenter__(self) -> AsyncSession:
        return self._session

    async def __aexit__(self, *_exc: object) -> bool:
        return False


@pytest_asyncio.fixture
async def world() -> AsyncIterator[dict[str, Any]]:
    async with transactional_session() as s:
        ids: dict[str, Any] = {"session": s}
        for name, role in (("alice", "editor"), ("bob", "editor"), ("admin", "admin")):
            user = User(
                id=uuid.uuid4(),
                email=f"chat-{uuid.uuid4().hex[:8]}@test.io",
                hashed_password="x" * 60,
                full_name="Chat Search Test",
                role=role,
                locale="en",
                is_active=True,
                metadata_={},
            )
            s.add(user)
            ids[name] = user.id
        await s.flush()
        project = Project(name="Chat search", owner_id=ids["alice"])
        s.add(project)
        await s.flush()
        loose = ChatSession(user_id=ids["alice"], project_id=None, title="Private")
        scoped = ChatSession(user_id=ids["alice"], project_id=project.id, title="On the project")
        s.add_all([loose, scoped])
        await s.flush()
        m_loose = ChatMessage(session_id=loose.id, role="user", content="my salary talk")
        m_scoped = ChatMessage(session_id=scoped.id, role="user", content="draft for the client")
        s.add_all([m_loose, m_scoped])
        await s.flush()
        s.expunge_all()
        ids.update(
            project=str(project.id),
            loose=str(m_loose.id),
            scoped=str(m_scoped.id),
            bim=str(uuid.uuid4()),
        )
        yield ids


def _points(w: dict[str, Any]) -> list[dict[str, Any]]:
    """What the vector store holds: two chat messages and one BIM element."""
    return [
        {"id": w["loose"], "collection": COLLECTION_CHAT, "project_id": ""},
        {"id": w["scoped"], "collection": COLLECTION_CHAT, "project_id": w["project"]},
        {"id": w["bim"], "collection": COLLECTION_BIM_ELEMENTS, "project_id": ""},
    ]


async def _search(
    w: dict[str, Any], monkeypatch: pytest.MonkeyPatch, reader: str | None, project_id: str | None = None
) -> set[str]:
    from app.modules.search import service as search_service

    async def _vector_track(collection: str, *_a: object, project_id: str | None = None, **_k: object):
        return [
            VectorHit(
                id=p["id"],
                score=0.9,
                text="zz",
                module="chat",
                project_id=p["project_id"],
                tenant_id="",
                payload={"title": "zz"},
                collection=collection,
            )
            for p in _points(w)
            if p["collection"] == collection and (project_id is None or p["project_id"] == project_id)
        ]

    monkeypatch.setattr(search_service, "search_collection", _vector_track)
    monkeypatch.setattr(search_service, "async_session_factory", lambda: _SharedSession(w["session"]))
    response = await search_service.unified_search_service(
        _QUERY,
        user_id=str(w[reader]) if reader else None,
        types=[COLLECTION_CHAT, COLLECTION_BIM_ELEMENTS],
        project_id=project_id,
    )
    return {hit.id for hit in response.hits}


@pytest.mark.asyncio
async def test_the_author_finds_both_of_her_conversations(world: dict[str, Any], monkeypatch) -> None:
    ids = await _search(world, monkeypatch, "alice")
    assert {world["loose"], world["scoped"]} <= ids


@pytest.mark.asyncio
@pytest.mark.parametrize("reader", ["bob", "admin", None])
async def test_nobody_else_finds_a_conversation_outside_any_project(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, reader: str | None
) -> None:
    ids = await _search(world, monkeypatch, reader)
    assert world["loose"] not in ids, f"{reader} read Alice's private chat"
    assert world["scoped"] not in ids, f"{reader} read Alice's project chat"


@pytest.mark.asyncio
@pytest.mark.parametrize("reader", ["bob", "admin"])
async def test_a_project_scoped_search_does_not_show_another_members_chat(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, reader: str
) -> None:
    # The router has already let this reader into the project; the
    # conversation is still Alice's.
    ids = await _search(world, monkeypatch, reader, project_id=world["project"])
    assert world["scoped"] not in ids


@pytest.mark.asyncio
@pytest.mark.parametrize("reader", ["alice", "bob"])
async def test_a_hit_whose_project_was_not_resolved_is_not_shown_to_a_fenced_reader(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, reader: str
) -> None:
    ids = await _search(world, monkeypatch, reader)
    assert world["bim"] not in ids


@pytest.mark.asyncio
async def test_an_admin_still_sees_hits_outside_the_chat_collection(world: dict[str, Any], monkeypatch) -> None:
    ids = await _search(world, monkeypatch, "admin")
    assert world["bim"] in ids
