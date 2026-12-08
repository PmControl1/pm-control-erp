"""NEW-2: a folder of drawings dropped on the file manager hit 429 after 30 files.

Plain document uploads shared the per-user limit sized for uploads that start
a conversion (BIM, CAD, takeoff: 30 a minute). Since PR #32 the client waits a
429 out and retries, so the folder arrives, but 58 files took two minutes.
Documents and resumable sessions have their own allowance now; the conversion
uploads keep theirs.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.core.rate_limiter import RateLimiter

USER = str(uuid.uuid4())


@pytest.fixture
def route(monkeypatch):
    import app.core.rate_limiter as limits
    import app.modules.documents.folder_permissions_service as folders
    from app.modules.documents import router as documents_router

    # Fresh buckets at their configured sizes, so other tests' calls do not count.
    monkeypatch.setattr(
        documents_router,
        "document_upload_limiter",
        RateLimiter(max_requests=limits.document_upload_limiter.max_requests, window_seconds=60),
    )

    async def _member(*_args, **_kwargs) -> None:
        pass

    async def _owner(*_args, **_kwargs) -> str:
        return "owner"

    monkeypatch.setattr(documents_router, "_verify_project_membership_or_404", _member)
    monkeypatch.setattr(folders, "folder_access_for", _owner)
    monkeypatch.setattr(documents_router, "_doc_to_response", lambda doc: doc)

    class _Service:
        async def upload_document(self, *_args, **_kwargs):
            return SimpleNamespace(revision_code=None, drawing_number=None)

    async def upload() -> object:
        return await documents_router.upload_document(
            session=None,
            project_id=uuid.uuid4(),
            category="drawing",
            revision_code=None,
            drawing_number=None,
            file=None,
            content_length=None,
            user_id=USER,
            _perm=None,
            service=_Service(),
        )

    return upload


async def test_a_folder_of_a_hundred_drawings_goes_through_in_one_minute(route) -> None:
    for _ in range(100):
        await route()


async def test_the_document_allowance_still_has_an_end(route) -> None:
    from app.core.rate_limiter import document_upload_limiter

    for _ in range(document_upload_limiter.max_requests):
        await route()
    with pytest.raises(HTTPException) as throttled:
        await route()
    assert throttled.value.status_code == 429


def test_uploads_that_start_a_conversion_keep_their_tighter_limit() -> None:
    from app.core.rate_limiter import document_upload_limiter, upload_limiter

    assert upload_limiter.max_requests == 30
    assert document_upload_limiter.max_requests > upload_limiter.max_requests
