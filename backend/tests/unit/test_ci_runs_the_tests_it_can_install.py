"""CI runs the tests whose packages it can install (AUD-063).

76 backend tests skipped in CI because ``qdrant-client`` and ``jsonschema``
were outside the ``dev`` extra CI installs. They are in it now, and the
``tests._import_skips`` plugin fails a CI run that skips on a missing package
nobody chose to leave out.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import textwrap
import tomllib
from pathlib import Path

import pytest

from tests import _import_skips

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent


def _dev_extra() -> set[str]:
    data = tomllib.loads((BACKEND / "pyproject.toml").read_text(encoding="utf-8"))
    return {
        re.split(r"[<>=!~\[ ;]", spec, maxsplit=1)[0].lower()
        for spec in data["project"]["optional-dependencies"]["dev"]
    }


def test_the_dev_extra_carries_the_packages_the_unit_suites_import() -> None:
    assert {"qdrant-client", "jsonschema"} <= _dev_extra()


def test_ci_loads_the_import_skip_guard_in_the_test_shards() -> None:
    workflow = (REPO / ".github/workflows/pmpm-ci.yml").read_text(encoding="utf-8")
    shard_step = workflow.split("- name: Unit, module and app tests", 1)[1].split("- name:", 1)[0]
    assert "-p tests._import_skips" in shard_step


@pytest.mark.parametrize(
    ("reason", "package"),
    [
        ("could not import 'qdrant_client.http.models': No module named 'qdrant_client'", "qdrant_client.http.models"),
        ("could not import 'jsonschema': No module named 'jsonschema'", "jsonschema"),
        ("could not import 'sentence_transformers': No module named 'sentence_transformers'", None),
        ("could not import 'celery': No module named 'celery'", None),
        ("needs the optional 'server' extra (celery); ci-postgres installs .[dev,server]", None),
        ("the proactor loop and WinError 64 are Windows-only", None),
    ],
)
def test_only_an_unexplained_missing_package_counts(reason: str, package: str | None) -> None:
    assert _import_skips.missing_package(reason) == package


def _run(tmp_path: Path, body: str) -> subprocess.CompletedProcess[str]:
    """Run one test file in its own pytest process with the guard loaded."""
    (tmp_path / "test_probe.py").write_text(textwrap.dedent(body), encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(BACKEND)}
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "test_probe.py",
            "-q",
            "-rs",
            "-p",
            "tests._import_skips",
            "-p",
            "no:cacheprovider",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_a_run_that_skips_on_a_missing_package_fails(tmp_path: Path) -> None:
    run = _run(
        tmp_path,
        """
        import pytest
        def test_it():
            pytest.importorskip("a_package_nobody_installed_xyz")
        """,
    )
    assert run.returncode == pytest.ExitCode.TESTS_FAILED, run.stdout + run.stderr
    assert "skipped because a package is not installed" in run.stdout
    assert "a_package_nobody_installed_xyz" in run.stdout


def test_a_module_level_skip_on_a_missing_package_fails_too(tmp_path: Path) -> None:
    run = _run(
        tmp_path,
        """
        import pytest
        pytest.importorskip("a_package_nobody_installed_xyz")
        def test_it():
            pass
        """,
    )
    assert run.returncode == pytest.ExitCode.TESTS_FAILED, run.stdout + run.stderr


def test_a_skip_that_names_its_extra_does_not_fail(tmp_path: Path) -> None:
    run = _run(
        tmp_path,
        """
        import pytest
        def test_it():
            pytest.importorskip("a_package_nobody_installed_xyz", reason="needs the [heavy] extra")
        """,
    )
    assert run.returncode == pytest.ExitCode.OK, run.stdout + run.stderr
