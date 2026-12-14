"""PM Cost ORM models.

Tables:
    pm_member_financials - per-project financials permission grant for a user.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import GUID, Base, _utcnow


class PMMemberFinancials(Base):
    """Per-project financials permission grant for a project member.

    Kept in its own table so the core ``oe_teams_membership`` table stays
    untouched. Absence of a row means a non-admin member may not see financial
    data (budgets, amounts, rates, prices, financial documents or BOQs) on that
    project.
    """

    __tablename__ = "pm_member_financials"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "user_id",
            name="uq_pm_member_financials_project_user",
        ),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("oe_projects_project.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("oe_users_user.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    granted_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("oe_users_user.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
    )
    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utcnow,
        server_default=func.now(),
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<PMMemberFinancials project={self.project_id} user={self.user_id}>"
