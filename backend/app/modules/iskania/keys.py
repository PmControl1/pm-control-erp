"""Storage keys. Everything lives under ``iskania/<project>/`` in the private storage backend."""

from __future__ import annotations

import uuid


def _root(project_id: uuid.UUID) -> str:
    return f"iskania/{project_id}"


def original(project_id: uuid.UUID, batch_id: uuid.UUID, file_index: int) -> str:
    return f"{_root(project_id)}/batches/{batch_id}/originals/f{file_index}.pdf"


def page_image(project_id: uuid.UUID, batch_id: uuid.UUID, page_id: str, kind: str) -> str:
    return f"{_root(project_id)}/batches/{batch_id}/pages/{page_id}.{kind}.jpg"


def packet(project_id: uuid.UUID, request_id: uuid.UUID, issue_version: int, suffix: str = "") -> str:
    return f"{_root(project_id)}/requests/{request_id}/v{issue_version}/packet{suffix}.pdf"


def cover(project_id: uuid.UUID, request_id: uuid.UUID, issue_version: int) -> str:
    return f"{_root(project_id)}/requests/{request_id}/v{issue_version}/cover.pdf"


def signed_cover(project_id: uuid.UUID, request_id: uuid.UUID, cover_id: str) -> str:
    return f"{_root(project_id)}/requests/{request_id}/signed/{cover_id}.pdf"


def export(project_id: uuid.UUID, batch_id: uuid.UUID, stamp: str) -> str:
    return f"{_root(project_id)}/batches/{batch_id}/export/{stamp}.zip"
