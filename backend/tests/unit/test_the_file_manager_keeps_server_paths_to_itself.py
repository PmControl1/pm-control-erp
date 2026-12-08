"""NEW-1: the file manager told every project member where the server keeps files.

Selecting a file showed its absolute path on the server
(``/home/<account>/.../uploads/<project>/<file>``) as the "Path" in the details
pane, and ``/files/locations/`` listed every storage root. Those fields exist
for the desktop app, whose user owns the disk and opens the folder in the OS.
Off the desktop the path is the file's path inside the project, and no root is
named.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.modules.projects import router as projects_router
from app.modules.projects.file_manager_schemas import FileListResponse, FileRow, FileTreeNode, StorageLocations
from app.modules.projects.file_manager_service import (
    files_for_client,
    locations_for_client,
    tree_for_client,
)

PROJECT = str(uuid.uuid4())
HOST_PATH = f"/home/synthetic-account/.openestimator/uploads/{PROJECT}/contracts/site-plan.pdf"


def _listing() -> FileListResponse:
    row = FileRow(
        id=str(uuid.uuid4()),
        kind="document",
        name="site-plan.pdf",
        project_id=PROJECT,
        physical_path=HOST_PATH,
        relative_path="contracts/site-plan.pdf",
    )
    return FileListResponse(project_id=PROJECT, items=[row], total=1, limit=200, offset=0)


def _locations() -> StorageLocations:
    return StorageLocations(
        project_id=PROJECT,
        project_name="Synthetic",
        uploads_root=f"/home/synthetic-account/.openestimator/uploads/{PROJECT}",
        dwg_root="/srv/synthetic/dwg_uploads",
        notes=["DWG drawings are stored flat under /srv/synthetic/dwg_uploads"],
    )


@pytest.fixture
def server(monkeypatch) -> None:
    monkeypatch.delenv("OE_DESKTOP", raising=False)


def test_a_file_row_names_its_path_inside_the_project(server) -> None:
    row = files_for_client(_listing()).items[0]
    assert row.physical_path == "contracts/site-plan.pdf"


def test_the_tree_names_no_folder_on_the_server(server) -> None:
    node = FileTreeNode(
        id="document",
        label="Documents",
        physical_path=f"/home/synthetic-account/.openestimator/uploads/{PROJECT}",
        children=[FileTreeNode(id="x", label="x", physical_path="/srv/synthetic/x")],
    )
    scrubbed = tree_for_client([node])[0]
    assert scrubbed.physical_path is None
    assert scrubbed.children[0].physical_path is None


def test_the_locations_name_no_root(server) -> None:
    payload = locations_for_client(_locations()).model_dump_json()
    assert "/home/" not in payload and "/srv/" not in payload


def test_the_desktop_app_still_gets_the_real_paths(monkeypatch) -> None:
    monkeypatch.setenv("OE_DESKTOP", "1")
    assert files_for_client(_listing()).items[0].physical_path == HOST_PATH
    assert locations_for_client(_locations()).dwg_root == "/srv/synthetic/dwg_uploads"


async def test_the_listing_endpoint_answers_with_the_scrubbed_rows(server, monkeypatch) -> None:
    async def _access(*_args, **_kwargs):
        return SimpleNamespace(name="Synthetic")

    async def _list(*_args, **_kwargs):
        return _listing()

    monkeypatch.setattr(projects_router, "_verify_project_access", _access)
    monkeypatch.setattr(projects_router, "fm_list_files", _list)

    response = await projects_router.file_manager_list(
        uuid.UUID(PROJECT),
        user_id=str(uuid.uuid4()),
        payload={},
        session=None,
        service=None,
        category=None,
        kinds=None,
        extension=None,
        q=None,
        sort="modified",
        limit=200,
        offset=0,
    )

    assert HOST_PATH not in response.model_dump_json()
