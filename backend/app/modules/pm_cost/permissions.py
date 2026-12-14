"""PM Cost permission registration."""

from __future__ import annotations

from app.core.permissions import Role, permission_registry


def register_pm_cost_permissions() -> None:
    """Register RBAC permissions for the ``pm_cost`` module."""
    permission_registry.register_module_permissions(
        "pm_cost",
        {
            "pm_cost.financials.read": Role.VIEWER,
            "pm_cost.financials.manage": Role.ADMIN,
        },
    )
