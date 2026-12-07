# DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
# Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
"""Unit tests for :mod:`app.modules.file_trash`.

Coverage:
    * Soft-deleting a document → original row gone, trash row holds full payload.
    * Restoring a trash row → original kind table gets the row back; restored_at set.
    * Restoring already-restored row → 409.
    * ``purge_expired_trash`` removes only rows past their retention_days
      window; younger rows are untouched.
    * ``purge`` requires the matching restore_token (403 on mismatch).
    * Stats endpoint returns count + bytes for non-restored / non-purged rows.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.documents.models import Document  # noqa: F401 — register model
from app.modules.file_trash.models import FileTrash
from app.modules.file_trash.service import FileTrashService, purge_expired_trash
from app.modules.projects.models import Project  # noqa: F401 — register model
from app.modules.users.models import User  # noqa: F401 — register model
from tests._pg import transactional_session


@pytest_asyncio.fixture
async def session() -> AsyncSession:
    # PostgreSQL session inside an outer transaction that is rolled back on
    # teardown; the shared unit database already holds the full schema, so no
    # create_all is needed. The service's own commit() becomes a SAVEPOINT
    # release, visible within the test but undone afterwards.
    async with transactional_session() as s:
        yield s


async def _seed_project(session: AsyncSession) -> tuple[uuid.UUID, uuid.UUID]:
    """Return (user_id, project_id) so trash rows have valid FK targets."""
    user = User(
        email=f"trash-{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="hashed",
        full_name="Trash Tester",
        role="admin",
    )
    session.add(user)
    await session.flush()

    project = Project(
        name="Trash Project",
        owner_id=user.id,
    )
    session.add(project)
    await session.flush()
    return user.id, project.id


async def _seed_document(session: AsyncSession, project_id: uuid.UUID) -> Document:
    doc = Document(
        project_id=project_id,
        name="contract-v1.pdf",
        description="Test contract",
        category="contract",
        file_size=4096,
        mime_type="application/pdf",
        file_path="/tmp/contract-v1.pdf",
        version=1,
        uploaded_by="tester",
    )
    session.add(doc)
    await session.flush()
    return doc


@pytest.mark.asyncio
async def test_soft_delete_removes_original_and_snapshots_payload(
    session: AsyncSession,
) -> None:
    user_id, project_id = await _seed_project(session)
    doc = await _seed_document(session, project_id)
    doc_id = doc.id
    doc_name = doc.name

    svc = FileTrashService(session)
    trash = await svc.soft_delete(
        project_id=project_id,
        kind="document",
        original_id=str(doc_id),
        canonical_name=doc_name,
        actor_id=user_id,
    )

    # Original gone.
    refreshed = await session.get(Document, doc_id)
    assert refreshed is None

    # Trash row has the snapshot.
    assert trash.original_kind == "document"
    assert trash.original_id == str(doc_id)
    assert trash.canonical_name == doc_name
    assert trash.payload_json["name"] == doc_name
    assert trash.payload_json["category"] == "contract"
    assert trash.payload_json["file_size"] == 4096
    assert trash.trashed_by_id == user_id
    assert trash.retention_days == 30
    assert trash.restored_at is None
    assert trash.purged_at is None
    assert trash.restore_token  # non-empty


@pytest.mark.asyncio
async def test_soft_delete_with_explicit_payload_keeps_original_alone(
    session: AsyncSession,
) -> None:
    """When payload is supplied, the service does NOT touch the source row.

    This is the path used by callers that already hold the row in
    memory and want to remove it themselves (or by tests that don't
    have a real row to point at)."""
    _user_id, project_id = await _seed_project(session)
    fake_id = uuid.uuid4().hex

    svc = FileTrashService(session)
    trash = await svc.soft_delete(
        project_id=project_id,
        kind="report",  # arbitrary kind, no real row needed
        original_id=fake_id,
        canonical_name="manual.snapshot",
        payload={
            "name": "manual.snapshot",
            "size_bytes": 8192,
            # GeneratedReport NOT NULL columns the snapshot must carry so
            # the trash row could be restored.
            "project_id": str(project_id),
            "generated_at": "2026-01-01T00:00:00+00:00",
            "report_type": "manual",
            "title": "Manual snapshot",
        },
    )
    assert trash.payload_json["size_bytes"] == 8192
    assert trash.file_size == 8192  # derived property


@pytest.mark.asyncio
async def test_restore_recreates_original_row(session: AsyncSession) -> None:
    user_id, project_id = await _seed_project(session)
    doc = await _seed_document(session, project_id)
    doc_id = doc.id

    svc = FileTrashService(session)
    trash = await svc.soft_delete(
        project_id=project_id,
        kind="document",
        original_id=str(doc_id),
        canonical_name=doc.name,
        actor_id=user_id,
    )

    restored = await svc.restore(trash.id, actor_id=user_id)
    assert restored.restored_at is not None
    assert restored.restored_by_id == user_id

    # Document is back in the kind table.
    rows = (await session.execute(select(Document).where(Document.project_id == project_id))).scalars().all()
    assert len(rows) == 1
    assert rows[0].name == "contract-v1.pdf"
    assert rows[0].file_size == 4096


@pytest.mark.asyncio
async def test_restore_twice_raises_409(session: AsyncSession) -> None:
    from fastapi import HTTPException

    user_id, project_id = await _seed_project(session)
    doc = await _seed_document(session, project_id)
    svc = FileTrashService(session)
    trash = await svc.soft_delete(
        project_id=project_id,
        kind="document",
        original_id=str(doc.id),
        canonical_name=doc.name,
        actor_id=user_id,
    )
    await svc.restore(trash.id, actor_id=user_id)
    with pytest.raises(HTTPException) as exc_info:
        await svc.restore(trash.id, actor_id=user_id)
    assert exc_info.value.status_code == 409


@pytest.mark.asyncio
async def test_purge_requires_matching_token(session: AsyncSession) -> None:
    from fastapi import HTTPException

    _user_id, project_id = await _seed_project(session)
    svc = FileTrashService(session)
    trash = await svc.soft_delete(
        project_id=project_id,
        kind="report",
        original_id=uuid.uuid4().hex,
        canonical_name="x",
        payload={
            "name": "x",
            "project_id": str(project_id),
            "generated_at": "2026-01-01T00:00:00+00:00",
            "report_type": "manual",
            "title": "x",
        },
    )

    with pytest.raises(HTTPException) as exc_info:
        await svc.purge(trash.id, confirm_token="wrong-token")
    assert exc_info.value.status_code == 403

    # With the right token the row is gone.
    await svc.purge(trash.id, confirm_token=trash.restore_token)
    again = await session.get(FileTrash, trash.id)
    assert again is None


@pytest.mark.asyncio
async def test_purge_expired_trash_removes_only_old_rows(
    session: AsyncSession,
) -> None:
    user_id, project_id = await _seed_project(session)
    svc = FileTrashService(session)

    # One old row (40 days ago) — should be purged.
    old = await svc.soft_delete(
        project_id=project_id,
        kind="report",
        original_id="old-id",
        canonical_name="old.pdf",
        payload={
            "name": "old.pdf",
            "project_id": str(project_id),
            "generated_at": "2026-01-01T00:00:00+00:00",
            "report_type": "manual",
            "title": "old.pdf",
        },
        retention_days=30,
        actor_id=user_id,
    )
    old.trashed_at = datetime.now(UTC) - timedelta(days=40)
    await session.flush()

    # One fresh row — must survive.
    young = await svc.soft_delete(
        project_id=project_id,
        kind="report",
        original_id="young-id",
        canonical_name="young.pdf",
        payload={
            "name": "young.pdf",
            "project_id": str(project_id),
            "generated_at": "2026-01-01T00:00:00+00:00",
            "report_type": "manual",
            "title": "young.pdf",
        },
        retention_days=30,
        actor_id=user_id,
    )

    purged = await purge_expired_trash(session)
    assert purged == 1

    # Old row is gone, young row still there.
    assert await session.get(FileTrash, old.id) is None
    assert await session.get(FileTrash, young.id) is not None


@pytest.mark.asyncio
async def test_purge_expired_respects_per_row_retention(
    session: AsyncSession,
) -> None:
    """A row trashed 10 days ago with retention_days=7 is expired; a row
    trashed 10 days ago with retention_days=30 is not."""
    _user_id, project_id = await _seed_project(session)
    svc = FileTrashService(session)

    a = await svc.soft_delete(
        project_id=project_id,
        kind="report",
        original_id="short",
        canonical_name="a",
        payload={
            "name": "a",
            "project_id": str(project_id),
            "generated_at": "2026-01-01T00:00:00+00:00",
            "report_type": "manual",
            "title": "a",
        },
        retention_days=7,
    )
    b = await svc.soft_delete(
        project_id=project_id,
        kind="report",
        original_id="long",
        canonical_name="b",
        payload={
            "name": "b",
            "project_id": str(project_id),
            "generated_at": "2026-01-01T00:00:00+00:00",
            "report_type": "manual",
            "title": "b",
        },
        retention_days=30,
    )
    ten_days_ago = datetime.now(UTC) - timedelta(days=10)
    a.trashed_at = ten_days_ago
    b.trashed_at = ten_days_ago
    await session.flush()

    purged = await purge_expired_trash(session)
    assert purged == 1
    assert await session.get(FileTrash, a.id) is None
    assert await session.get(FileTrash, b.id) is not None


@pytest.mark.asyncio
async def test_stats_counts_only_active_trash(session: AsyncSession) -> None:
    _user_id, project_id = await _seed_project(session)
    svc = FileTrashService(session)

    a = await svc.soft_delete(
        project_id=project_id,
        kind="report",
        original_id="id-a",
        canonical_name="a",
        payload={
            "name": "a",
            "size_bytes": 1024,
            "project_id": str(project_id),
            "generated_at": "2026-01-01T00:00:00+00:00",
            "report_type": "manual",
            "title": "a",
        },
    )
    b = await svc.soft_delete(
        project_id=project_id,
        kind="report",
        original_id="id-b",
        canonical_name="b",
        payload={
            "name": "b",
            "size_bytes": 2048,
            "project_id": str(project_id),
            "generated_at": "2026-01-01T00:00:00+00:00",
            "report_type": "manual",
            "title": "b",
        },
    )
    # Mark `a` as restored so stats ignores it.
    a.restored_at = datetime.now(UTC)
    await session.flush()

    count, rows, oldest, newest = await svc.repo.stats_for_project(project_id)
    assert count == 1
    assert rows[0].id == b.id
    total_bytes = sum(r.file_size for r in rows)
    assert total_bytes == 2048
    assert oldest is not None
    assert newest is not None


# -- Access and storage hardening (AUD-005) ------------------------------------


@pytest.mark.asyncio
async def test_soft_delete_refuses_a_file_of_another_project(session: AsyncSession) -> None:
    """Naming project B while trashing A's file must not delete A's file."""
    from fastapi import HTTPException

    _, project_a = await _seed_project(session)
    _, project_b = await _seed_project(session)
    doc = await _seed_document(session, project_a)

    with pytest.raises(HTTPException) as denied:
        await FileTrashService(session).soft_delete(project_id=project_b, kind="document", original_id=str(doc.id))
    assert denied.value.status_code == 404
    assert await session.get(Document, doc.id) is not None


@pytest.mark.asyncio
async def test_soft_delete_needs_write_on_a_restricted_folder(session: AsyncSession) -> None:
    from fastapi import HTTPException

    from app.modules.documents.folder_permissions_service import grant_permission
    from app.modules.teams.models import Team, TeamMembership

    owner_id, project_id = await _seed_project(session)
    member = User(email=f"m-{uuid.uuid4().hex[:8]}@example.com", hashed_password="x", role="editor")
    granted = User(email=f"g-{uuid.uuid4().hex[:8]}@example.com", hashed_password="x", role="editor")
    session.add_all([member, granted])
    await session.flush()
    team = Team(project_id=project_id, name="Default", is_default=True)
    session.add(team)
    await session.flush()
    session.add_all(
        [TeamMembership(team_id=team.id, user_id=member.id), TeamMembership(team_id=team.id, user_id=granted.id)]
    )
    await session.flush()
    # A grant to someone else restricts the contract folder; ``member`` has none.
    await grant_permission(
        session,
        project_id=project_id,
        user_id=granted.id,
        scope_kind="document",
        scope_path="contract",
        role="viewer",
        granted_by=owner_id,
    )
    doc = await _seed_document(session, project_id)

    with pytest.raises(HTTPException) as denied:
        await FileTrashService(session).soft_delete(
            project_id=project_id, kind="document", original_id=str(doc.id), actor_id=member.id
        )
    assert denied.value.status_code == 404
    assert await session.get(Document, doc.id) is not None


@pytest.mark.asyncio
async def test_restore_goes_back_into_the_trash_rows_own_project(session: AsyncSession) -> None:
    """A snapshot naming another project (a legacy or forged row) restores into the trash row's project."""
    _, project_a = await _seed_project(session)
    _, project_b = await _seed_project(session)
    svc = FileTrashService(session)
    forged = await svc.soft_delete(
        project_id=project_b,
        kind="document",
        original_id=str(uuid.uuid4()),
        payload={
            "id": str(uuid.uuid4()),
            "project_id": str(project_a),
            "name": "x.pdf",
            "category": "other",
            "file_size": 1,
            "mime_type": "application/pdf",
            "file_path": "/tmp/x.pdf",
            "version": 1,
            "uploaded_by": "t",
        },
    )
    await svc.restore(forged.id)
    restored = (await session.execute(select(Document).where(Document.name == "x.pdf"))).scalar_one()
    assert restored.project_id == project_b


@pytest.mark.asyncio
async def test_purge_removes_the_file_but_never_outside_the_data_roots(
    session: AsyncSession,
    tmp_path,
    monkeypatch,  # type: ignore[no-untyped-def]
) -> None:
    from app.modules.documents import service as documents_service

    monkeypatch.setattr(documents_service, "UPLOAD_BASE", tmp_path)
    _, project_id = await _seed_project(session)
    svc = FileTrashService(session)

    inside = tmp_path / "inside.pdf"
    inside.write_bytes(b"%PDF-1.4")
    doc = await _seed_document(session, project_id)
    doc.file_path = str(inside)
    await session.flush()
    trashed = await svc.soft_delete(project_id=project_id, kind="document", original_id=str(doc.id))
    await svc.purge(trashed.id, confirm_token=trashed.restore_token)
    assert not inside.exists()

    outside = tmp_path.parent / f"outside-{uuid.uuid4().hex[:6]}.txt"
    outside.write_text("not the app's")
    forged = await svc.soft_delete(
        project_id=project_id,
        kind="document",
        original_id=str(uuid.uuid4()),
        payload={
            "id": str(uuid.uuid4()),
            "project_id": str(project_id),
            "name": "y",
            "file_path": str(outside),
            "category": "other",
            "file_size": 1,
            "mime_type": "text/plain",
            "version": 1,
            "uploaded_by": "t",
        },
    )
    await svc.purge(forged.id, confirm_token=forged.restore_token)
    assert outside.exists()


@pytest.mark.asyncio
async def test_the_http_route_does_not_take_a_client_snapshot(session: AsyncSession) -> None:
    from fastapi import HTTPException

    from app.modules.file_trash import router as trash_router
    from app.modules.file_trash.schemas import TrashSoftDeleteRequest

    owner_id, project_id = await _seed_project(session)
    body = TrashSoftDeleteRequest(
        project_id=project_id,
        kind="document",
        original_id=str(uuid.uuid4()),
        payload={
            "id": str(uuid.uuid4()),
            "project_id": str(project_id),
            "name": "z",
            "file_path": "/etc/hostname",
            "category": "other",
            "file_size": 1,
            "mime_type": "text/plain",
            "version": 1,
            "uploaded_by": "t",
        },
    )
    with pytest.raises(HTTPException) as refused:
        await trash_router.soft_delete(
            payload=body, session=session, user_id=str(owner_id), service=FileTrashService(session)
        )
    assert refused.value.status_code == 422
