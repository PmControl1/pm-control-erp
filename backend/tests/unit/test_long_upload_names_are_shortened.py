# DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
# Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
"""A file with a long name uploads anywhere a short one does (AUD-029).

Windows allows 255 characters in a file name, and in Cyrillic that is 510
bytes. The document store learned to shorten such a name in PR #24; three
other upload paths kept the raw one and answered 500:

* the BIM CAD upload named the model after the file, past the 255
  characters a model name may have;
* the DWG drawing upload and the PDF takeoff upload each put a copy in the
  Documents hub whose ``name`` column is 255 characters. That insert is meant
  to be best effort, but its failure left the transaction unusable, so the
  drawing or takeoff upload failed with it.

These run on the conftest PostgreSQL, because the failure is the column
refusing the value.
"""

from __future__ import annotations

import io
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from fastapi import BackgroundTasks, UploadFile
from sqlalchemy import select

import app.modules.documents.models  # noqa: F401
import app.modules.dwg_takeoff.models  # noqa: F401
import app.modules.projects.models  # noqa: F401
import app.modules.takeoff.models  # noqa: F401
import app.modules.users.models  # noqa: F401
from app.core.upload_names import DISK_NAME_MAX_BYTES, NAME_MAX_CHARS, disk_filename, display_filename

# 301 characters before the extension: past every name column, and past what
# a Linux file name holds once it is UTF-8.
LONG_STEM = "Чертеж-" * 43
MINIMAL_DXF = b"  0\r\nSECTION\r\n  2\r\nHEADER\r\n  0\r\nENDSEC\r\n  0\r\nEOF\r\n"
MINIMAL_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


@pytest_asyncio.fixture
async def db_session():
    from app.config import get_settings

    get_settings.cache_clear()
    from app.database import Base, async_session_factory, engine

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_session_factory() as session:
        yield session
        await session.rollback()


async def _seed_project(session) -> tuple[uuid.UUID, uuid.UUID]:
    from app.modules.projects.models import Project
    from app.modules.users.models import User

    user = User(email=f"names-{uuid.uuid4().hex[:8]}@test.io", hashed_password="x", full_name="Name Tester")
    session.add(user)
    await session.flush()
    project = Project(name="Long names", owner_id=user.id)
    session.add(project)
    await session.flush()
    return project.id, user.id


def test_a_long_name_keeps_its_extension_and_fits() -> None:
    name = LONG_STEM + ".dxf"

    shown = display_filename(name)
    stored = disk_filename(shown)

    assert len(shown) <= NAME_MAX_CHARS
    assert shown.startswith("Чертеж-") and shown.endswith(".dxf")
    assert len(stored.encode()) <= DISK_NAME_MAX_BYTES
    assert stored.endswith(".dxf")


@pytest.mark.asyncio
async def test_a_drawing_with_a_long_name_uploads(db_session, tmp_path: Path) -> None:
    from app.modules.documents.models import Document
    from app.modules.dwg_takeoff import service as dwg_service
    from app.modules.dwg_takeoff.service import DwgTakeoffService

    project_id, user_id = await _seed_project(db_session)
    upload = UploadFile(filename=LONG_STEM + ".dxf", file=io.BytesIO(MINIMAL_DXF))

    with patch.object(dwg_service, "_dwg_data_base", return_value=str(tmp_path)):
        drawing = await DwgTakeoffService(db_session).upload_drawing(project_id, upload, str(user_id))
    # The request commits here; a poisoned transaction would refuse.
    await db_session.flush()

    assert drawing.filename.endswith(".dxf") and len(drawing.filename) <= NAME_MAX_CHARS
    hub_copy = (await db_session.execute(select(Document).where(Document.project_id == project_id))).scalar_one()
    assert hub_copy.name == drawing.filename


@pytest.mark.asyncio
async def test_a_takeoff_pdf_with_a_long_name_uploads(db_session, tmp_path: Path) -> None:
    from app.modules.documents.models import Document
    from app.modules.takeoff import router as takeoff_router
    from app.modules.takeoff import service as takeoff_service
    from app.modules.takeoff.service import TakeoffService

    project_id, user_id = await _seed_project(db_session)
    upload = UploadFile(filename=LONG_STEM + ".pdf", file=io.BytesIO(MINIMAL_PDF))

    with (
        patch.object(takeoff_router, "verify_project_access", new=AsyncMock(return_value=None)),
        patch.object(takeoff_service, "_takeoff_documents_dir", return_value=tmp_path),
        # The page parse runs in a child process; this test is about the name.
        patch.object(takeoff_service, "_parse_pdf_isolated", new=AsyncMock(return_value=None)),
    ):
        result = await takeoff_router.upload_document(
            user_id=str(user_id),
            file=upload,
            project_id=str(project_id),
            service=TakeoffService(db_session),
            session=db_session,
        )
    await db_session.flush()

    assert result["filename"].endswith(".pdf") and len(result["filename"]) <= NAME_MAX_CHARS
    hub_copy = (await db_session.execute(select(Document).where(Document.project_id == project_id))).scalar_one()
    assert hub_copy.name == result["filename"]


class _Stored(Exception):
    """Raised in place of saving the CAD file: the model row was made by then."""


@pytest.mark.asyncio
async def test_a_cad_model_with_a_long_name_is_created() -> None:
    from app.modules.bim_hub import router as bim_router

    service = AsyncMock()
    service.create_model.return_value.id = uuid.uuid4()
    ifc = b"ISO-10303-21;\nHEADER;\nENDSEC;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n"

    with (
        patch.object(bim_router, "_verify_project_access", new=AsyncMock(return_value=None)),
        patch.object(bim_router.upload_limiter, "is_allowed", new=lambda _key: (True, 0)),
        patch.object(bim_router, "_refuse_if_converter_cannot_run", new=lambda _ext: None),
        patch("app.modules.boq.cad_import.find_converter", return_value=Path("/usr/bin/true")),
        patch.object(bim_router.bim_file_storage, "save_original_cad_from_path", new=AsyncMock(side_effect=_Stored)),
        pytest.raises(_Stored),
    ):
        await bim_router.upload_cad_file(
            background_tasks=BackgroundTasks(),
            project_id=str(uuid.uuid4()),
            name="",
            discipline="architecture",
            parent_model_id=None,
            conversion_depth="standard",
            file=UploadFile(filename=LONG_STEM + ".ifc", file=io.BytesIO(ifc)),
            user_id="user-1",
            _perm=None,
            service=service,
        )

    created = service.create_model.call_args.args[0]
    assert created.name.startswith("Чертеж-") and len(created.name) <= NAME_MAX_CHARS


def _hub_copy_refused():
    """Make the Documents hub copy fail to insert, whatever the upload is called."""
    from app.modules.documents.models import Document

    def overlong(**fields):
        fields["name"] = "x" * (NAME_MAX_CHARS + 1)
        return Document(**fields)

    return patch("app.modules.documents.models.Document", side_effect=overlong)


@pytest.mark.asyncio
async def test_a_refused_hub_copy_does_not_fail_the_drawing(db_session, tmp_path: Path) -> None:
    """The copy is a convenience: when its insert fails, the drawing still lands."""
    from app.modules.documents.models import Document
    from app.modules.dwg_takeoff import service as dwg_service
    from app.modules.dwg_takeoff.service import DwgTakeoffService

    project_id, user_id = await _seed_project(db_session)
    upload = UploadFile(filename="plan.dxf", file=io.BytesIO(MINIMAL_DXF))

    with patch.object(dwg_service, "_dwg_data_base", return_value=str(tmp_path)), _hub_copy_refused():
        drawing = await DwgTakeoffService(db_session).upload_drawing(project_id, upload, str(user_id))
    await db_session.flush()

    assert drawing.filename == "plan.dxf"
    rows = (await db_session.execute(select(Document).where(Document.project_id == project_id))).scalars().all()
    assert rows == []


@pytest.mark.asyncio
async def test_a_refused_hub_copy_does_not_fail_the_takeoff_upload(db_session, tmp_path: Path) -> None:
    from app.modules.documents.models import Document
    from app.modules.takeoff import router as takeoff_router
    from app.modules.takeoff import service as takeoff_service
    from app.modules.takeoff.service import TakeoffService

    project_id, user_id = await _seed_project(db_session)

    with (
        patch.object(takeoff_router, "verify_project_access", new=AsyncMock(return_value=None)),
        patch.object(takeoff_service, "_takeoff_documents_dir", return_value=tmp_path),
        patch.object(takeoff_service, "_parse_pdf_isolated", new=AsyncMock(return_value=None)),
        _hub_copy_refused(),
    ):
        result = await takeoff_router.upload_document(
            user_id=str(user_id),
            file=UploadFile(filename="plan.pdf", file=io.BytesIO(MINIMAL_PDF)),
            project_id=str(project_id),
            service=TakeoffService(db_session),
            session=db_session,
        )
    await db_session.flush()

    assert result["filename"] == "plan.pdf"
    rows = (await db_session.execute(select(Document).where(Document.project_id == project_id))).scalars().all()
    assert rows == []
