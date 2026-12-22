"""scripts/ci_scope.py: what a pull request's CI run tests.

A quick lane only where the tests of a change can be named, and always with
the tests that read across backend/ and frontend/ (AUD-062). Everything else
runs everything.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("ci_scope", ROOT / "scripts" / "ci_scope.py")
assert _spec and _spec.loader
ci_scope = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = ci_scope  # the dataclasses look their module up
_spec.loader.exec_module(ci_scope)


@pytest.fixture
def tree(tmp_path: Path) -> tuple[Path, Path]:
    backend, frontend = tmp_path / "backend", tmp_path / "frontend"
    files = {
        backend / "tests/modules/iskania/test_api.py": "def test_x(): pass\n",
        backend / "app/modules/iskania/test_beside.py": "def test_y(): pass\n",
        backend / "app/modules/iskania/service.py": "x = 1\n",
        backend / "tests/unit/test_names_iskania.py": "from app.modules.iskania import service\n",
        backend / "tests/unit/test_other_module.py": "from app.modules.contracts import service\n",
        backend / "tests/unit/test_reads_frontend.py": "PATH = ROOT / 'frontend' / 'src'\n",
        backend / "tests/unit/test_walks_the_tree.py": "files = list(APP.rglob('*.py'))\n",
        frontend / "src/modules/iskania/a.test.ts": "it('a', () => {});\n",
        frontend / "src/features/boq/reads.test.ts": "readFileSync('../backend/app/x.py');\n",
        frontend / "src/features/boq/plain.test.ts": "it('b', () => {});\n",
    }
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return backend, frontend


def _scope(tree: tuple[Path, Path], *changed: str) -> dict[str, str]:
    backend, frontend = tree
    return ci_scope.scope_for(list(changed), backend=backend, frontend=frontend).outputs()


def test_a_backend_module_runs_its_tests_and_the_cross_reading_ones(tree) -> None:
    out = _scope(tree, "backend/app/modules/iskania/service.py")
    assert out["backend"] == "quick" and out["image"] == "skip"
    assert out["backend_targets"].split() == [
        "app/modules/iskania/test_beside.py",
        "tests/modules/iskania/test_api.py",
        "tests/unit/test_names_iskania.py",
        "tests/unit/test_reads_frontend.py",
        "tests/unit/test_walks_the_tree.py",
    ]
    # The frontend half still runs what reads the backend.
    assert out["frontend"] == "quick"
    assert out["frontend_targets"].split() == ["src/features/boq/reads.test.ts"]


def test_a_frontend_module_runs_its_folder_and_the_cross_reading_tests(tree) -> None:
    out = _scope(tree, "frontend/src/modules/iskania/ReviewScreen.tsx", "frontend/src/features/boq/plain.test.ts")
    # A changed test file inside a folder runs the whole folder.
    assert out["frontend_targets"].split() == [
        "src/features/boq/",
        "src/features/boq/reads.test.ts",
        "src/modules/iskania/",
    ]
    assert "tests/unit/test_reads_frontend.py" in out["backend_targets"].split()
    assert "tests/modules/iskania/test_api.py" not in out["backend_targets"].split()


def test_docs_and_this_ci_run_only_the_cross_reading_tests(tree) -> None:
    out = _scope(tree, "docs/modules/iskania.md", "scripts/ci_scope.py", ".github/workflows/pmpm-ci.yml")
    assert out["backend"] == out["frontend"] == "quick"
    assert out["backend_targets"].split() == ["tests/unit/test_reads_frontend.py", "tests/unit/test_walks_the_tree.py"]


@pytest.mark.parametrize(
    "path",
    [
        "backend/app/core/config.py",
        "backend/app/config.py",
        "backend/pyproject.toml",
        "backend/alembic/versions/v999.py",
        "backend/tests/conftest.py",
        "backend/tests/pg/test_x.py",
        "frontend/package.json",
        "frontend/src/shared/ui/Button.tsx",
        "frontend/src/app/layout/Sidebar.tsx",
        "frontend/src/modules/ModuleRoutes.tsx",
        "packs/bulgaria-bg/manifest.py",
        "scripts/check_repo_hygiene.py",
        "harness/tests/smoke.spec.ts",
        "deploy/docker/Dockerfile.unified",
        "data/prices.csv",
        ".github/workflows/repo-hygiene.yml",
    ],
)
def test_anything_shared_runs_everything(tree, path: str) -> None:
    out = _scope(tree, "backend/app/modules/iskania/service.py", path)
    assert out == {
        "backend": "full",
        "backend_targets": "",
        "frontend": "full",
        "frontend_targets": "",
        "image": "build",
    }


def test_the_real_tree_has_cross_reading_tests_on_both_sides() -> None:
    assert len(ci_scope.backend_cross_tests()) > 100
    assert len(ci_scope.frontend_cross_tests()) > 10
    assert "tests/modules/iskania/test_api.py" in ci_scope.module_tests("iskania")
