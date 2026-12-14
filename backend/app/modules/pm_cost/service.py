"""Business logic and permission helpers for PM Cost financials access.

The single canonical check is :func:`can_see_financials`. Downstream PM Control
tasks (T06a, T06b, T14a, T20) and the BOQ financials gate all call it.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Role, _resolve_role
from app.modules.pm_cost.models import PMMemberFinancials
from app.modules.pm_cost.repository import MemberFinancialsRepository
from app.modules.projects.access import membership_exists, project_access
from app.modules.projects.models import Project
from app.modules.users.models import User


def _extract_uuid(value: object) -> uuid.UUID | None:
    if isinstance(value, uuid.UUID):
        return value
    if value is None:
        return None
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError, AttributeError):
        return None


def _extract_project_id(project: Any) -> uuid.UUID | None:
    if isinstance(project, uuid.UUID | str):
        return _extract_uuid(project)
    return _extract_uuid(getattr(project, "id", None))


def _extract_user_id_and_role(user: Any) -> tuple[uuid.UUID | None, str | None, bool]:
    """Return ``(user_id, role_or_none, is_active_ok)`` without hitting the DB.

    ``role_or_none`` is ``None`` when only a bare ID was passed, signalling the
    caller to read the live ``User`` row from the database.
    """
    if user is None:
        return None, None, False
    if isinstance(user, uuid.UUID | str):
        return _extract_uuid(user), None, True
    if isinstance(user, Mapping):
        uid = _extract_uuid(user.get("sub") or user.get("id") or user.get("user_id"))
        raw_role = user.get("role")
        role_str = str(raw_role) if raw_role is not None else ""
        return uid, role_str, True
    # ORM User or duck-typed user object
    uid = _extract_uuid(getattr(user, "id", None))
    is_active = bool(getattr(user, "is_active", True)) and getattr(user, "deleted_at", None) is None
    raw_role = getattr(user, "role", None)
    role_str = str(raw_role) if raw_role is not None else ""
    return uid, role_str, is_active


async def _resolve_user_admin_and_active(
    session: AsyncSession,
    user: Any,
) -> tuple[uuid.UUID | None, bool, bool]:
    """Return ``(user_id, is_active, is_admin)``."""
    uid, role_str, active_ok = _extract_user_id_and_role(user)
    if uid is None or not active_ok:
        return None, False, False

    if role_str is None:
        db_user = await session.get(User, uid)
        if db_user is None or not db_user.is_active or db_user.deleted_at is not None:
            return uid, False, False
        role_str = str(db_user.role or "")

    return uid, True, _resolve_role(role_str) == Role.ADMIN


async def _can_see_financials_with_session(
    session: AsyncSession,
    user: Any,
    project: Any,
) -> bool:
    pid = _extract_project_id(project)
    if pid is None:
        return False

    uid, is_active, is_admin = await _resolve_user_admin_and_active(session, user)
    if uid is None or not is_active:
        return False
    if is_admin:
        return True

    access = (await project_access(session, [pid], uid)).get(pid)
    if access is None or access.is_archived:
        return False
    if not (access.is_owned_by(str(uid)) or access.is_member):
        return False

    return await MemberFinancialsRepository(session).has_grant(pid, uid)


async def can_see_financials(
    user: Any,
    project: Any,
    *,
    session: AsyncSession | None = None,
) -> bool:
    """Return True iff *user* is allowed to view financial data for *project*.

    Rules:
    - Active administrators always have access.
    - Non-admin users must be an active member (or owner) of a live
      (non-archived) project AND hold an explicit row in
      ``pm_member_financials`` for that project.
    - Accepts a ``User`` ORM model, a DB-rehydrated JWT payload dict, or a user
      UUID/string; *project* may be a ``Project`` ORM model or a UUID/string.
    - When *session* is omitted, opens a short-lived read session from
      ``async_session_factory``. Pass the request's active ``AsyncSession``
      when checking inside an uncommitted transaction.
    """
    if session is not None:
        return await _can_see_financials_with_session(session, user, project)

    from app.database import async_session_factory

    async with async_session_factory() as own_session:
        return await _can_see_financials_with_session(own_session, user, project)


async def require_financials(
    user: Any,
    project: Any,
    *,
    session: AsyncSession | None = None,
) -> None:
    """Raise HTTP 403 unless :func:`can_see_financials` is True."""
    if not await can_see_financials(user, project, session=session):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Financials permission required for this project",
        )


async def financials_project_ids(
    session: AsyncSession,
    user: Any,
) -> set[uuid.UUID] | None:
    """Live project IDs where *user* may see financials, or ``None`` for admins.

    Mirrors :func:`app.dependencies.accessible_project_ids`: ``None`` means
    unrestricted (active admin), while a ``set`` (possibly empty) restricts a
    non-admin caller to live projects they belong to AND hold a
    ``pm_member_financials`` grant on.
    """
    uid, is_active, is_admin = await _resolve_user_admin_and_active(session, user)
    if uid is None or not is_active:
        return set()
    if is_admin:
        return None

    stmt = (
        select(Project.id)
        .join(PMMemberFinancials, PMMemberFinancials.project_id == Project.id)
        .where(
            PMMemberFinancials.user_id == uid,
            Project.status != "archived",
            (Project.owner_id == uid) | membership_exists(Project.__table__.c.id, uid),
        )
    )
    rows = (await session.execute(stmt)).scalars().all()
    return {r if isinstance(r, uuid.UUID) else uuid.UUID(str(r)) for r in rows}


async def user_has_any_financials(session: AsyncSession, user: Any) -> bool:
    """Return True if *user* is an admin or holds financials on at least one live project."""
    allowed = await financials_project_ids(session, user)
    return allowed is None or bool(allowed)


class MemberFinancialsService:
    """Manage per-project financials permission grants."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = MemberFinancialsRepository(session)

    async def list_grants(self, project_id: uuid.UUID) -> list[PMMemberFinancials]:
        """List all financials grants on a live project."""
        project = await self.session.get(Project, project_id)
        if project is None or project.status == "archived":
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
        return await self.repo.list_for_project(project_id)

    async def grant(
        self,
        project_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        granted_by: uuid.UUID | None,
    ) -> PMMemberFinancials:
        """Grant financials permission on *project_id* to a project member."""
        access = (await project_access(self.session, [project_id], user_id)).get(project_id)
        if access is None or access.is_archived:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

        target_user = await self.session.get(User, user_id)
        if target_user is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
        if not target_user.is_active or target_user.deleted_at is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot grant financials to an inactive user",
            )

        if not (access.is_owned_by(str(user_id)) or access.is_member):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User must be a member of the project before granting financials permission",
            )

        return await self.repo.grant(project_id, user_id, granted_by)

    async def revoke(self, project_id: uuid.UUID, user_id: uuid.UUID) -> None:
        """Revoke financials permission on *project_id* from *user_id*."""
        project = await self.session.get(Project, project_id)
        if project is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
        deleted = await self.repo.revoke(project_id, user_id)
        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Financials permission grant not found",
            )
