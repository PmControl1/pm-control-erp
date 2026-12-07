# DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
# Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
"""Persistent module state -- tracks enabled/disabled status across restarts.

Stores state in a JSON file alongside the database.  Core modules cannot be disabled.

File location resolution:
1. Explicit ``data_dir`` argument
2. The instance data directory, ``OE_DATA_DIR`` > ``DATA_DIR`` >
   ``OE_CLI_DATA_DIR`` (the container sets ``OE_DATA_DIR=/data``)
3. Directory containing the SQLite database (from ``DATABASE_URL``)
4. ``~/.openestimate/``
"""

from __future__ import annotations

import json
import logging
import os
import shutil
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

logger = logging.getLogger(__name__)

STATE_FILENAME = "module_states.json"


@dataclass
class ModuleState:
    """Persisted state for a single module."""

    name: str
    enabled: bool = True
    installed_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    disabled_at: str | None = None


# Instance state that used to land in the home-directory fallback. The image's
# home is /app, inside the container, so every recreate (each upgrade) lost
# module toggles, the applied partner pack and the workspace identity
# (AUD-015). Copied once into the data directory when it has none yet.
_INSTANCE_STATE_FILES = (
    STATE_FILENAME,
    "pack_state.json",
    "partner_pack_state.json",
    "workspace_id.json",
)


def instance_data_dir_override() -> Path | None:
    """The data directory the operator named, if any.

    ``OE_DATA_DIR`` > ``DATA_DIR`` > ``OE_CLI_DATA_DIR``, the same precedence
    as ``app.core.storage.resolve_data_dir`` and the JWT secret store, so the
    instance's state lives with its uploads and secret.
    """
    for name in ("OE_DATA_DIR", "DATA_DIR", "OE_CLI_DATA_DIR"):
        value = (os.environ.get(name) or "").strip()
        if value:
            return Path(value).expanduser()
    return None


def _home_state_dir() -> Path | None:
    try:
        return Path.home() / ".openestimate"
    except RuntimeError:
        return None


def _adopt_legacy_state(target: Path) -> None:
    """Copy state files left in the home-directory fallback into ``target``.

    Only files ``target`` does not have yet, so a later write there is never
    overwritten, and never moved, so a rollback to an older release still
    finds them where it looks.
    """
    legacy = _home_state_dir()
    if legacy is None:
        return
    try:
        if legacy.resolve() == target.resolve() or not legacy.is_dir():
            return
        for name in _INSTANCE_STATE_FILES:
            source, dest = legacy / name, target / name
            if source.is_file() and not dest.exists():
                target.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, dest)
                logger.info("Adopted %s from %s into %s", name, legacy, target)
    except OSError as exc:
        logger.warning("Could not adopt instance state from %s: %s", legacy, exc)


def _resolve_data_dir(data_dir: Path | None = None) -> Path:
    """Determine the directory where ``module_states.json`` should live."""
    if data_dir is not None:
        return data_dir

    override = instance_data_dir_override()
    if override is not None:
        _adopt_legacy_state(override)
        return override

    # Try to derive from DATABASE_URL (SQLite path)
    db_url = os.environ.get("DATABASE_URL", "")
    if "sqlite" in db_url:
        # sqlite+aiosqlite:///./openestimate.db  or  sqlite+aiosqlite:////abs/path.db
        parts = db_url.split("///", 1)
        if len(parts) == 2:
            db_path = Path(parts[1]).resolve()
            if db_path.parent.exists():
                return db_path.parent

    # Fallback
    fallback = Path.home() / ".openestimate"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def load_module_states(data_dir: Path | None = None) -> dict[str, ModuleState]:
    """Load persisted module states from disk.

    Returns an empty dict if the file does not exist yet.
    """
    resolved = _resolve_data_dir(data_dir)
    path = resolved / STATE_FILENAME

    if not path.exists():
        return {}

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        states: dict[str, ModuleState] = {}
        for name, data in raw.items():
            if isinstance(data, dict):
                states[name] = ModuleState(
                    name=data.get("name", name),
                    enabled=data.get("enabled", True),
                    installed_at=data.get("installed_at", ""),
                    disabled_at=data.get("disabled_at"),
                )
            else:
                # Legacy format: simple bool
                states[name] = ModuleState(name=name, enabled=bool(data))
        return states
    except Exception:
        logger.exception("Failed to read %s - starting with empty state", path)
        return {}


def save_module_states(
    states: dict[str, ModuleState],
    data_dir: Path | None = None,
) -> None:
    """Persist module states to disk as JSON."""
    resolved = _resolve_data_dir(data_dir)
    resolved.mkdir(parents=True, exist_ok=True)
    path = resolved / STATE_FILENAME

    payload = {name: asdict(state) for name, state in states.items()}
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        logger.debug("Module states saved to %s (%d entries)", path, len(states))
    except Exception:
        logger.exception("Failed to save module states to %s", path)
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def get_module_state(
    module_name: str,
    data_dir: Path | None = None,
) -> ModuleState:
    """Return persisted state for a single module, defaulting to enabled."""
    states = load_module_states(data_dir)
    return states.get(module_name, ModuleState(name=module_name, enabled=True))


def set_module_enabled(
    module_name: str,
    enabled: bool,
    *,
    core_modules: set[str] | None = None,
    data_dir: Path | None = None,
) -> ModuleState:
    """Enable or disable a module and persist the change.

    Raises:
        ValueError: If ``module_name`` is a core module and ``enabled`` is
            false. Turning a core module on is always allowed: the rule is that
            core cannot be switched off, and applying it in both directions
            made enabling one fail with a message about disabling it. Nothing
            asked to enable a loaded core module until modules started being
            installed while the server runs, at which point loading a generated
            module's dependencies walks straight into it.
    """
    if core_modules and module_name in core_modules and not enabled:
        raise ValueError(f"Module '{module_name}' is a core module and cannot be disabled.")

    states = load_module_states(data_dir)
    now = datetime.now(UTC).isoformat()

    if module_name in states:
        state = states[module_name]
        state.enabled = enabled
        if not enabled:
            state.disabled_at = now
        else:
            state.disabled_at = None
    else:
        state = ModuleState(
            name=module_name,
            enabled=enabled,
            installed_at=now,
            disabled_at=now if not enabled else None,
        )
        states[module_name] = state

    save_module_states(states, data_dir)
    return state
