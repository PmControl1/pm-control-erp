"""PM Cost module: project-level financials permissions and PM Control cost services."""

from __future__ import annotations

import logging

from app.modules.pm_cost.service import (
    can_see_financials,
    financials_project_ids,
    require_financials,
    user_has_any_financials,
)

logger = logging.getLogger(__name__)

__all__ = [
    "can_see_financials",
    "financials_project_ids",
    "require_financials",
    "user_has_any_financials",
]


async def on_startup() -> None:
    """Register ``pm_cost`` RBAC permissions and idempotently seed default area kinds."""
    from app.modules.pm_cost.permissions import register_pm_cost_permissions

    register_pm_cost_permissions()

    # Seed the 8 canonical firm area kinds on a fresh deployment (empty table only,
    # race-safe via PostgreSQL ON CONFLICT DO NOTHING). Existing deployments that
    # already have area kinds (even if customised or deactivated) are left untouched.
    try:
        from app.database import async_session_factory
        from app.modules.pm_cost.repository import AreaKindRepository

        async with async_session_factory() as session:
            repo = AreaKindRepository(session)
            if not await repo.has_any():
                await repo.ensure_defaults()
                await session.commit()
    except Exception:  # noqa: BLE001 - never abort module load if DB is unavailable in unit tests
        logger.debug("pm_cost: skipped startup default area-kind seed (DB not ready)", exc_info=True)
