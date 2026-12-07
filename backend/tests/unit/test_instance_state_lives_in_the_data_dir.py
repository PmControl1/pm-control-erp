"""Instance state lives in the data directory, not the home directory (AUD-015).

The image sets ``OE_DATA_DIR=/data`` (a volume) and the app user's home is
``/app``, inside the container. Module toggles, the applied partner pack, the
workspace identity and modules built in the Module Builder were written under
the home directory, so each container recreate, which every upgrade is, lost
them. They now follow the data directory, and state an older release left in
the home directory is copied over once.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core import module_state
from app.core.module_runtime_root import attach_runtime_root, runtime_modules_dir
from app.core.partner_pack import state as pack_state


@pytest.fixture
def instance(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    home, data = tmp_path / "home", tmp_path / "data"
    home.mkdir()
    for name in ("OE_DATA_DIR", "DATA_DIR", "OE_CLI_DATA_DIR", "OE_RUNTIME_MODULES_DIR", "DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("OE_DATA_DIR", str(data))
    return home, data


def test_module_toggles_are_written_to_the_data_dir(instance: tuple[Path, Path]) -> None:
    home, data = instance
    module_state.set_module_enabled("oe_rfi", False)
    assert (data / module_state.STATE_FILENAME).is_file()
    assert not (home / ".openestimate" / module_state.STATE_FILENAME).exists()
    assert module_state.load_module_states()["oe_rfi"].enabled is False


def test_the_partner_pack_and_workspace_identity_follow(instance: tuple[Path, Path]) -> None:
    _home, data = instance
    assert pack_state._resolve_state_dir() == data
    from app.main import _workspace_id_path

    assert _workspace_id_path().parent == data


def test_built_modules_are_kept_in_the_data_dir(instance: tuple[Path, Path]) -> None:
    _home, data = instance
    assert runtime_modules_dir() == data / "modules"


def test_state_an_older_release_left_at_home_is_adopted(instance: tuple[Path, Path]) -> None:
    home, data = instance
    legacy = home / ".openestimate"
    legacy.mkdir()
    (legacy / module_state.STATE_FILENAME).write_text(
        json.dumps({"oe_rfi": {"name": "oe_rfi", "enabled": False}}), encoding="utf-8"
    )
    (legacy / "pack_state.json").write_text(json.dumps({"slug": "bulgaria-bg"}), encoding="utf-8")
    (legacy / "workspace_id.json").write_text(json.dumps({"workspace_id": "ws-aud-015"}), encoding="utf-8")

    assert module_state.load_module_states()["oe_rfi"].enabled is False
    for name in (module_state.STATE_FILENAME, "pack_state.json", "workspace_id.json"):
        assert (data / name).read_bytes() == (legacy / name).read_bytes()


def test_adoption_never_overwrites_newer_state(instance: tuple[Path, Path]) -> None:
    home, data = instance
    legacy = home / ".openestimate"
    legacy.mkdir()
    (legacy / module_state.STATE_FILENAME).write_text(json.dumps({"oe_rfi": {"enabled": False}}), encoding="utf-8")
    data.mkdir()
    (data / module_state.STATE_FILENAME).write_text(json.dumps({"oe_rfi": {"enabled": True}}), encoding="utf-8")
    assert module_state.load_module_states()["oe_rfi"].enabled is True


def test_modules_installed_at_home_are_adopted(instance: tuple[Path, Path]) -> None:
    home, data = instance
    built = home / ".openestimator" / "modules" / "oe_custom_site_log"
    built.mkdir(parents=True)
    (built / "spec.json").write_text("{}", encoding="utf-8")
    root = attach_runtime_root(create=True)
    try:
        assert (data / "modules" / "oe_custom_site_log" / "spec.json").is_file()
        assert built.is_dir()
    finally:
        if root is not None:
            import importlib

            package = importlib.import_module("app.modules")
            if str(root) in package.__path__:
                package.__path__.remove(str(root))


def test_without_a_data_dir_the_home_fallback_is_unchanged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("OE_DATA_DIR", "DATA_DIR", "OE_CLI_DATA_DIR", "OE_RUNTIME_MODULES_DIR", "DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert module_state._resolve_data_dir() == tmp_path / ".openestimate"
    assert runtime_modules_dir() == tmp_path / ".openestimator" / "modules"
