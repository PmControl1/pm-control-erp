"""Pydantic schemas for PM Cost financials permissions."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class FinancialsGrantResponse(BaseModel):
    """A single project-member financials permission grant."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    user_id: uuid.UUID
    granted_by: uuid.UUID | None = None
    granted_at: datetime


class FinancialsGrantListResponse(BaseModel):
    """Paginated-envelope listing of financials grants for a project."""

    items: list[FinancialsGrantResponse]
    total: int


class FinancialsStatusResponse(BaseModel):
    """Whether a user can see financial content on a project."""

    project_id: uuid.UUID
    user_id: uuid.UUID
    can_see_financials: bool
