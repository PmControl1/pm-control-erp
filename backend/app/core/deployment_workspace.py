"""Deployment-wide workspace profile and screen allowlist.

Follows the single-row, worker-cached pattern of :mod:`app.modules.ai.workspace`.

When the administrator saves ``active_profile = "pm_supervision"``, it overrides
every user's own profile choice across the deployment:
- The outer API gate (:mod:`app.middleware.deployment_workspace_gate`) restricts
  non-admin users to the ``pm_supervision`` preset's modules, any extra screens
  explicitly switched on by an administrator, and the core endpoints required by
  the frontend shell. Everything else returns HTTP 403.
- The frontend workspace hook reads this setting so the sidebar follows it.
- With no setting stored (or ``active_profile`` unset), everything behaves
  identically to today so existing profiles and harness checks remain unchanged.
"""

from __future__ import annotations

import asyncio
import logging
import posixpath
import re
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import GUID, Base

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

#: Preset key for the PM Control supervision deployment profile.
PM_SUPERVISION_PROFILE = "pm_supervision"

#: How often each worker re-reads the deployment workspace row from the database.
REFRESH_SECONDS = 10.0

#: Core API prefixes required by the frontend shell (auth, profile, branding,
#: module discovery, notifications, uploads, jobs, teams, locks, badges, packs,
#: licences and health). Deliberately excludes core screens such as ``/costs``,
#: ``/catalog``, ``/assemblies``, ``/dashboards``, ``/architecture-map`` and
#: ``/project-intelligence`` so the outer gate blocks them for non-admin staff
#: under ``pm_supervision`` unless an admin explicitly switches them on.
SHELL_CORE_PREFIXES: tuple[str, ...] = (
    "/api/health",
    "/api/source",
    "/api/system/status",
    "/api/system/version-check",
    "/api/system/data-security",
    "/api/system/modules",
    "/api/system/validation-rules",
    "/api/v1/auth",
    "/api/v1/users",
    "/api/v1/deployment-workspace",
    "/api/v1/deployment_workspace",
    "/api/v1/branding",
    "/api/v1/document-appearance",
    "/api/v1/company-profile",
    "/api/v1/licenses",
    "/api/v1/i18n",
    "/api/v1/modules",
    "/api/v1/notifications",
    "/api/v1/uploads",
    "/api/v1/jobs",
    "/api/v1/teams",
    "/api/v1/collaboration-locks",
    "/api/v1/collaboration_locks",
    "/api/v1/sidebar",
    "/api/v1/activity",
    "/api/v1/partner-pack",
    "/api/v1/packs",
    "/api/v1/client-errors",
    "/api/v1/client_errors",
    "/api/v1/feedback",
)

#: Secondary / alias API prefixes mounted outside ``/api/v1/<module>`` in
#: :func:`app.main.create_app`.
MODULE_EXTRA_API_PREFIXES: dict[str, tuple[str, ...]] = {
    "schedule": ("/api/v2/schedules",),
    "eac": ("/api/v2/eac/schedule-links",),
    "opencde_api": ("/api/v1/opencde",),
    "changeorders": ("/api/v1/variations",),
    "costmodel": ("/api/v1/finance/evm",),
    "tendering": ("/api/v1/procurement/tenders",),
    "coordination_hub": ("/api/v1/coordination",),
}

_SCREEN_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


class DeploymentWorkspaceConfig(Base):
    """Single-row deployment-wide workspace profile and extra-screen overrides."""

    __tablename__ = "oe_deployment_workspace_config"

    active_profile: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    enabled_extra_screens: Mapped[list[str]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
        server_default="[]",
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, default=None)

    def __repr__(self) -> str:
        return (
            f"<DeploymentWorkspaceConfig profile={self.active_profile!r} "
            f"extra_screens={len(self.enabled_extra_screens or [])}>"
        )


@dataclass(frozen=True, slots=True)
class DeploymentWorkspace:
    """Immutable in-memory snapshot of the deployment workspace setting."""

    active_profile: str | None
    enabled_extra_screens: frozenset[str] = frozenset()

    @property
    def is_pm_supervision(self) -> bool:
        """True when the deployment runs the ``pm_supervision`` profile."""
        return self.active_profile == PM_SUPERVISION_PROFILE


_current: DeploymentWorkspace | None = None
_refresh_task: asyncio.Task[None] | None = None


def current() -> DeploymentWorkspace | None:
    """Return the active deployment workspace snapshot, or None when unset."""
    return _current


def is_pm_supervision() -> bool:
    """True when this deployment is configured with the ``pm_supervision`` profile."""
    ws = _current
    return bool(ws is not None and ws.is_pm_supervision)


def set_current(value: DeploymentWorkspace | None) -> None:
    """Replace the worker-local deployment workspace snapshot."""
    global _current
    _current = value


def normalize_screen_key(raw: str) -> str:
    """Normalise a screen/module identifier (e.g. ``/field-diary`` -> ``field_diary``)."""
    cleaned = raw.strip().lstrip("/").rstrip("/").lower().replace("-", "_")
    return cleaned.removeprefix("oe_")


def is_known_screen_key(raw: str) -> bool:
    """Return True if *raw* normalises to a valid installed module/screen key."""
    key = normalize_screen_key(raw)
    if not _SCREEN_KEY_RE.match(key):
        return False

    from app.core.module_loader import MODULES_DIR, module_loader
    from app.core.onboarding_presets import _ALL_MODULES

    if key in _ALL_MODULES or key in MODULE_EXTRA_API_PREFIXES:
        return True
    if f"oe_{key}" in module_loader._manifests or key in module_loader._manifests:
        return True
    return (MODULES_DIR / key / "manifest.py").is_file()


def _normalise_screen_list(raw: object) -> frozenset[str]:
    if not isinstance(raw, list | tuple | set | frozenset):
        return frozenset()
    out: set[str] = set()
    for item in raw:
        if isinstance(item, str):
            norm = normalize_screen_key(item)
            if _SCREEN_KEY_RE.match(norm):
                out.add(norm)
    return frozenset(out)


def from_row(row: DeploymentWorkspaceConfig | None) -> DeploymentWorkspace | None:
    """Convert an ORM row into an immutable :class:`DeploymentWorkspace` snapshot."""
    if row is None:
        return None
    profile = (row.active_profile or "").strip() or None
    extra = _normalise_screen_list(row.enabled_extra_screens)
    if profile is None and not extra:
        return None
    return DeploymentWorkspace(active_profile=profile, enabled_extra_screens=extra)


async def load_row(session: AsyncSession) -> DeploymentWorkspaceConfig | None:
    """Load the single deployment workspace configuration row, if one exists."""
    from sqlalchemy import select

    row = await session.scalar(
        select(DeploymentWorkspaceConfig).order_by(DeploymentWorkspaceConfig.created_at).limit(1)
    )
    return row if isinstance(row, DeploymentWorkspaceConfig) else None


async def refresh() -> DeploymentWorkspace | None:
    """Re-read the deployment workspace setting from the database into this worker."""
    from app.database import async_session_factory

    async with async_session_factory() as session:
        row = await load_row(session)
    set_current(from_row(row))
    return _current


async def _refresh_forever() -> None:
    while True:
        await asyncio.sleep(REFRESH_SECONDS)
        try:
            await refresh()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Deployment workspace refresh failed; keeping last settings", exc_info=True)


async def start() -> None:
    """Load the deployment workspace setting now and keep it fresh for the worker's life."""
    global _refresh_task
    try:
        await refresh()
    except Exception:
        logger.warning(
            "Deployment workspace could not be loaded at startup; retrying in the background",
            exc_info=True,
        )
    if _refresh_task is None or _refresh_task.done():
        _refresh_task = asyncio.get_running_loop().create_task(
            _refresh_forever(),
            name="deployment-workspace-refresh",
        )


async def stop() -> None:
    """Cancel the refresh loop and clear worker state before the DB pool shuts down."""
    global _refresh_task
    task = _refresh_task
    try:
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
    finally:
        if _refresh_task is task:
            _refresh_task = None
        set_current(None)


def prefixes_for_module(module_key: str) -> tuple[str, ...]:
    """Return every API path prefix belonging to *module_key*."""
    key = normalize_screen_key(module_key)
    kebab = key.replace("_", "-")
    prefixes: list[str] = [f"/api/v1/{kebab}"]
    if kebab != key:
        prefixes.append(f"/api/v1/{key}")
    prefixes.extend(MODULE_EXTRA_API_PREFIXES.get(key, ()))
    return tuple(prefixes)


def allowed_api_prefixes(ws: DeploymentWorkspace) -> frozenset[str]:
    """Build the complete API prefix allowlist for a ``pm_supervision`` deployment."""
    from app.core.onboarding_presets import get_preset

    allowed: set[str] = set(SHELL_CORE_PREFIXES)
    preset = get_preset(PM_SUPERVISION_PROFILE)
    if preset is not None:
        for mod in preset.enabled_modules:
            allowed.update(prefixes_for_module(mod))
    for extra in ws.enabled_extra_screens:
        allowed.update(prefixes_for_module(extra))
    return frozenset(allowed)


def normalize_request_path(path: str) -> str:
    """Collapse repeated slashes and dot segments so traversal cannot bypass prefix checks."""
    if not path:
        return "/"
    raw = path if path.startswith("/") else "/" + path
    norm = posixpath.normpath(raw)
    # posixpath.normpath("//foo") preserves a leading double slash per POSIX; collapse it.
    while norm.startswith("//"):
        norm = norm[1:]
    return norm


def path_matches_prefix(normalized_path: str, prefix: str) -> bool:
    """Boundary-aware prefix match (``/api/v1/schedule`` never matches ``/api/v1/schedule-advanced``)."""
    clean_prefix = prefix.rstrip("/") or "/"
    return normalized_path == clean_prefix or normalized_path.startswith(clean_prefix + "/")


def is_api_path_allowed(path: str, ws: DeploymentWorkspace | None = None) -> bool:
    """Return True if *path* is permitted for non-admin users under the active deployment setting.

    Non-API paths (SPA frontend routes and static assets) always pass through.
    When no ``pm_supervision`` deployment setting is active, every path passes through.
    """
    active = _current if ws is None else ws
    if active is None or not active.is_pm_supervision:
        return True

    norm = normalize_request_path(path)
    if norm != "/api" and not norm.startswith("/api/"):
        return True

    return any(path_matches_prefix(norm, prefix) for prefix in allowed_api_prefixes(active))
