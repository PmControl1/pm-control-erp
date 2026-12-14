"""Unit tests for deployment workspace lifecycle, allowlist matching, and the pm_supervision preset."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest_asyncio

from app.core import deployment_workspace
from app.core.deployment_workspace import (
    PM_SUPERVISION_PROFILE,
    DeploymentWorkspace,
    allowed_api_prefixes,
    is_api_path_allowed,
    normalize_request_path,
    normalize_screen_key,
    path_matches_prefix,
)
from app.core.onboarding_presets import (
    _CORE_MODULES,
    COMPANY_PRESETS,
    get_preset,
)

EXPECTED_PM_SUPERVISION_MODULES = frozenset(
    {
        "projects",
        "documents",
        "file_versions",
        "file_approvals",
        "contacts",
        "bim_hub",
        "dwg_takeoff",
        "takeoff",
        "cad",
        "boq",
        "inspections",
        "punchlist",
        "ncr",
        "site_supervision",
        "schedule",
        "tasks",
        "deadlines",
        "daily_diary",
        "meetings",
        "file_search",
        "search",
        "erp_chat",
        "ai",
        "connectors",
        "einvoice",
        "pm_cost",
    }
)


@pytest_asyncio.fixture(autouse=True)
async def isolated_worker(monkeypatch):
    await deployment_workspace.stop()
    monkeypatch.setattr(deployment_workspace, "_refresh_task", None)
    monkeypatch.setattr(deployment_workspace, "_current", None)
    monkeypatch.setattr(deployment_workspace, "refresh", AsyncMock(return_value=None))
    yield
    await deployment_workspace.stop()


async def test_start_reuses_worker_and_stop_allows_a_clean_restart():
    await deployment_workspace.start()
    first = deployment_workspace._refresh_task
    assert first is not None and not first.done()
    await deployment_workspace.start()
    assert deployment_workspace._refresh_task is first

    await deployment_workspace.stop()
    assert first.cancelled()
    assert deployment_workspace._refresh_task is None
    await deployment_workspace.stop()

    await deployment_workspace.start()
    second = deployment_workspace._refresh_task
    assert second is not None and second is not first and not second.done()
    await deployment_workspace.stop()
    assert second.cancelled()
    assert deployment_workspace._refresh_task is None


async def test_stop_awaits_cleanup_of_an_inflight_refresh(monkeypatch):
    started = asyncio.Event()
    cleaning = asyncio.Event()
    allow_cleanup = asyncio.Event()
    cleaned = asyncio.Event()
    calls = 0

    async def refresh():
        nonlocal calls
        calls += 1
        if calls == 1:
            deployment_workspace.set_current(DeploymentWorkspace(active_profile=PM_SUPERVISION_PROFILE))
            return
        started.set()
        try:
            await asyncio.Future()
        finally:
            cleaning.set()
            await allow_cleanup.wait()
            cleaned.set()

    monkeypatch.setattr(deployment_workspace, "refresh", refresh)
    monkeypatch.setattr(deployment_workspace, "REFRESH_SECONDS", 0)
    stopping = None
    try:
        await deployment_workspace.start()
        worker = deployment_workspace._refresh_task
        await asyncio.wait_for(started.wait(), timeout=5)
        stopping = asyncio.create_task(deployment_workspace.stop())
        await asyncio.wait_for(cleaning.wait(), timeout=5)
        assert not stopping.done()
        assert not cleaned.is_set()
        allow_cleanup.set()
        await asyncio.wait_for(stopping, timeout=5)
        assert worker is not None and worker.cancelled()
        assert cleaned.is_set()
        assert deployment_workspace._refresh_task is None
        assert deployment_workspace.current() is None
    finally:
        allow_cleanup.set()
        if stopping is not None:
            await stopping


def test_pm_supervision_preset_has_exact_26_modules_and_leaves_core_untouched():
    preset = get_preset(PM_SUPERVISION_PROFILE)
    assert preset is not None
    assert PM_SUPERVISION_PROFILE in COMPANY_PRESETS
    assert len(preset.enabled_modules) == 26
    assert frozenset(preset.enabled_modules) == EXPECTED_PM_SUPERVISION_MODULES

    # _CORE_MODULES must stay untouched so existing presets behave identically.
    assert _CORE_MODULES == [
        "projects",
        "contacts",
        "dashboards",
        "project_intelligence",
        "notifications",
        "users",
        "teams",
        "uploads",
        "jobs",
        "search",
        "backup",
        "admin",
        "i18n_foundation",
        "collaboration_locks",
        "architecture_map",
        "costs",
        "catalog",
        "assemblies",
    ]
    # Core screens outside pm_supervision are excluded from its enabled_modules.
    for excluded_core in ("costs", "catalog", "assemblies", "dashboards", "architecture_map", "project_intelligence"):
        assert excluded_core not in preset.enabled_modules


def test_normalize_request_path_resists_traversal_and_repeated_slashes():
    assert normalize_request_path("") == "/"
    assert normalize_request_path("api/v1/costs") == "/api/v1/costs"
    assert normalize_request_path("//api/v1/costs/") == "/api/v1/costs"
    assert normalize_request_path("///api//v1/projects/../costs/items") == "/api/v1/costs/items"
    assert normalize_request_path("/api/v1/projects/./../cde/docs") == "/api/v1/cde/docs"


def test_path_matches_prefix_is_segment_boundary_aware():
    assert path_matches_prefix("/api/v1/schedule", "/api/v1/schedule") is True
    assert path_matches_prefix("/api/v1/schedule/123", "/api/v1/schedule") is True
    assert path_matches_prefix("/api/v1/schedule-advanced", "/api/v1/schedule") is False
    assert path_matches_prefix("/api/v1/schedule-advanced/123", "/api/v1/schedule") is False
    assert path_matches_prefix("/api/v1/schedule2", "/api/v1/schedule") is False


def test_normalize_screen_key():
    assert normalize_screen_key("/field-diary/") == "field_diary"
    assert normalize_screen_key("oe_costs") == "costs"
    assert normalize_screen_key("  CDE  ") == "cde"


def test_allowlist_blocks_hidden_duplicates_and_core_screens_until_toggled():
    ws = DeploymentWorkspace(active_profile=PM_SUPERVISION_PROFILE)

    # Non-API frontend routes pass through
    assert is_api_path_allowed("/", ws) is True
    assert is_api_path_allowed("/projects", ws) is True

    # Shell core & preset modules pass through
    for allowed in (
        "/api/health",
        "/api/v1/users/me/",
        "/api/v1/deployment-workspace/",
        "/api/v1/projects/",
        "/api/v1/documents/",
        "/api/v1/boq/boqs/",
        "/api/v1/pm-cost/projects/1/financials/me",
        "/api/v1/daily-diary/",
        "/api/v1/site-supervision/",
        "/api/v1/schedule/",
        "/api/v2/schedules/",
    ):
        assert is_api_path_allowed(allowed, ws) is True, f"expected allowed: {allowed}"

    # Hidden duplicates & core screens are denied
    for blocked in (
        "/api/v1/cde/",
        "/api/v1/contracts/",
        "/api/v1/field-diary/",
        "/api/v1/field_diary/",
        "/api/v1/payroll/",
        "/api/v1/costs/",
        "/api/v1/catalog/",
        "/api/v1/assemblies/",
        "/api/v1/dashboards/",
        "/api/v1/architecture-map/",
        "/api/v1/finance/",
        "/api/v1/schedule-advanced/",
        "/api/v1/projects/../costs/",
        "//api/v1/contracts/",
    ):
        assert is_api_path_allowed(blocked, ws) is False, f"expected blocked: {blocked}"

    # Toggling one hidden screen on opens only that screen
    ws_with_costs = DeploymentWorkspace(
        active_profile=PM_SUPERVISION_PROFILE,
        enabled_extra_screens=frozenset({"costs"}),
    )
    assert "/api/v1/costs" in allowed_api_prefixes(ws_with_costs)
    assert is_api_path_allowed("/api/v1/costs/", ws_with_costs) is True
    assert is_api_path_allowed("/api/v1/contracts/", ws_with_costs) is False
