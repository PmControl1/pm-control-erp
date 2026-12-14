"""PM Cost module: project-level financials permissions and PM Control cost services."""

from app.modules.pm_cost.service import (
    can_see_financials,
    financials_project_ids,
    require_financials,
    user_has_any_financials,
)

__all__ = [
    "can_see_financials",
    "financials_project_ids",
    "require_financials",
    "user_has_any_financials",
]


async def on_startup() -> None:
    """Register ``pm_cost`` RBAC permissions at application startup."""
    from app.modules.pm_cost.permissions import register_pm_cost_permissions

    register_pm_cost_permissions()
