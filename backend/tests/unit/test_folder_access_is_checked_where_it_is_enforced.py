"""AUD-085: folder access checked one folder and filed into another.

* An upload naming a category the documents module does not know
  (``category=contracts``) had its access checked against the kind-wide
  scope and was then stored under "other", so a member kept out of the
  "other" folder could still put files in it.
* A grant on a kind the server does not enforce (photos, BIM models) or on a
  folder that does not exist was stored and answered 201 while changing
  nothing.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.modules.documents.folder_permissions_models import stored_document_category
from app.modules.documents.schemas import FolderPermissionCreate

MEMBER = uuid.uuid4()


@pytest.mark.parametrize(("asked", "stored"), [("contracts", "other"), ("meeting", "other"), ("drawing", "drawing")])
def test_an_upload_is_filed_under_a_category_that_exists(asked: str, stored: str) -> None:
    assert stored_document_category(asked) == stored


async def test_the_upload_route_checks_the_folder_the_file_is_filed_in(monkeypatch) -> None:
    import app.modules.documents.folder_permissions_service as folders
    from app.modules.documents import router as documents_router

    asked_about: list[tuple[str, str | None]] = []

    async def _member(*_args, **_kwargs) -> None:
        pass

    async def _access(_session, *, project_id, user_id, scope_kind, scope_path) -> str | None:
        asked_about.append((scope_kind, scope_path))
        no_role: str | None = None  # no write access: the route stops with 404 here
        return no_role

    monkeypatch.setattr(documents_router, "_verify_project_membership_or_404", _member)
    monkeypatch.setattr(folders, "folder_access_for", _access)

    with pytest.raises(HTTPException) as refused:
        await documents_router.upload_document(
            session=None,
            project_id=uuid.uuid4(),
            category="contracts",
            revision_code=None,
            drawing_number=None,
            file=None,
            content_length=None,
            user_id=str(MEMBER),
            _perm=None,
            service=None,
        )

    assert refused.value.status_code == 404
    assert asked_about == [("document", "other")]


@pytest.mark.parametrize("kind", ["photo", "sheet", "bim_model", "no-such-kind"])
def test_a_grant_on_a_kind_nothing_enforces_is_refused(kind: str) -> None:
    with pytest.raises(ValidationError):
        FolderPermissionCreate(user_id=MEMBER, scope_kind=kind)


def test_a_grant_on_a_folder_that_does_not_exist_is_refused() -> None:
    with pytest.raises(ValidationError):
        FolderPermissionCreate(user_id=MEMBER, scope_kind="document", scope_path="contracts")


@pytest.mark.parametrize("path", [None, "", "contract", "other"])
def test_grants_on_documents_and_their_folders_are_accepted(path: str | None) -> None:
    grant = FolderPermissionCreate(user_id=MEMBER, scope_kind="document", scope_path=path)
    assert grant.scope_path == (path or None)
