"""Decide what a pull request's CI run has to test: everything, or a quick lane.

Pull requests get a quick lane when every change is confined to places whose
tests can be named: a backend module (its code, its tests under
tests/modules/<name>, its tests beside the code, and the unit tests that name
it), single unit test files, a frontend module or feature folder
(src/modules/<name>/, src/features/<name>/: the tests in that folder), single
frontend test files, the docs, or this CI's own files. Anything else - shared
backend or frontend code, packages, dependencies, configuration, packs, data,
the image or the harness - runs everything, as before.

Tests that read across the halves run in every quick lane, whatever changed:
backend tests that open files outside backend/ (the frontend, the docs, the
repository root) or walk whole trees, and frontend tests that open backend/ or
packs/. That is the gap AUD-062 found in the old path filter, which skipped a
whole half and let a pull request merge what the next push to main found red.

main is never scoped: every push to main runs everything, and only a green
run on main publishes the image the office deployment pulls. A quick lane can
therefore let a pull request merge what main then finds red, but it cannot
let that reach a deployment.

Usage:
    python scripts/ci_scope.py BASE_SHA [HEAD_SHA]

Writes ``backend``, ``backend_targets``, ``frontend``, ``frontend_targets`` and
``image`` to $GITHUB_OUTPUT when it is set, and prints them either way.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"

#: Files that change only what this CI decides, never what the product does.
CI_ONLY = {"scripts/ci_scope.py", ".github/workflows/pmpm-ci.yml"}

#: Changes that never need a test of their own (the cross-reading tests,
#: which run in every quick lane, still read them).
NO_TESTS = (
    re.compile(r"^docs/"),
    re.compile(r"\.md$"),
    re.compile(r"^\.github/(ISSUE_TEMPLATE|PULL_REQUEST)"),
)

#: A frontend module or feature folder, whose own tests are the ones to run.
FRONTEND_FOLDER = re.compile(r"^frontend/(src/(?:modules|features)/[^/]+/)")
#: A single frontend test file.
FRONTEND_TEST = re.compile(r"^frontend/((?:src|tests)/.+\.test\.tsx?)$")

#: Backend tests that read outside backend/ or walk whole trees.
_BACKEND_CROSS = re.compile(
    r"frontend[/'\"]|parents\[[2-9]\]|\.parent\.parent\.parent|REPO_ROOT|repo_root|\"\.\.\"|'\.\.'"
    r"|rglob\(|os\.walk\(|glob\(\"\*\*|glob\('\*\*"
)
#: Frontend tests that read the backend or the packs.
_FRONTEND_CROSS = re.compile(r"backend/|packs/|'backend'|\"backend\"")


@dataclass
class Scope:
    backend: str = "quick"  # quick | full
    frontend: str = "quick"
    image: str = "skip"  # skip | build
    backend_targets: list[str] = field(default_factory=list)
    frontend_targets: list[str] = field(default_factory=list)

    def full(self) -> None:
        self.backend = self.frontend = "full"
        self.image = "build"

    def outputs(self) -> dict[str, str]:
        return {
            "backend": self.backend,
            "backend_targets": " ".join(sorted(set(self.backend_targets)))
            if self.backend == "quick"
            else "",
            "frontend": self.frontend,
            "frontend_targets": " ".join(sorted(set(self.frontend_targets)))
            if self.frontend == "quick"
            else "",
            "image": self.image,
        }


def _test_files(directory: Path) -> list[Path]:
    return (
        sorted(p for p in directory.rglob("test_*.py") if "__pycache__" not in p.parts)
        if directory.is_dir()
        else []
    )


def backend_cross_tests(backend: Path = BACKEND) -> list[str]:
    """Backend test files that read outside backend/ or walk whole trees, relative to backend/."""
    out = []
    for base in (
        backend / "tests" / "unit",
        backend / "tests" / "modules",
        backend / "app",
    ):
        for path in _test_files(base):
            if _BACKEND_CROSS.search(
                path.read_text(encoding="utf-8", errors="replace")
            ):
                out.append(str(path.relative_to(backend)))
    return out


def frontend_cross_tests(frontend: Path = FRONTEND) -> list[str]:
    """Frontend test files that read the backend or the packs, relative to frontend/."""
    out = []
    for base in (frontend / "src", frontend / "tests"):
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.test.ts*")):
            if "node_modules" in path.parts:
                continue
            if _FRONTEND_CROSS.search(
                path.read_text(encoding="utf-8", errors="replace")
            ):
                out.append(str(path.relative_to(frontend)))
    return out


def module_tests(name: str, backend: Path = BACKEND) -> list[str]:
    """The tests of one backend module, relative to backend/."""
    out = [
        str(p.relative_to(backend))
        for p in _test_files(backend / "tests" / "modules" / name)
    ]
    out += [
        str(p.relative_to(backend))
        for p in _test_files(backend / "app" / "modules" / name)
    ]
    pattern = re.compile(rf"modules[./]{re.escape(name)}\b")
    for path in _test_files(backend / "tests" / "unit"):
        if pattern.search(path.read_text(encoding="utf-8", errors="replace")):
            out.append(str(path.relative_to(backend)))
    return out


def scope_for(
    changed: list[str], *, backend: Path = BACKEND, frontend: Path = FRONTEND
) -> Scope:
    """What a pull request with these changed files has to run."""
    s = Scope()
    for path in changed:
        if path in CI_ONLY or any(p.search(path) for p in NO_TESTS):
            continue
        m = re.match(r"^backend/(app/modules|tests/modules)/([A-Za-z0-9_]+)/", path)
        if m:
            s.backend_targets += module_tests(m.group(2), backend)
            continue
        if re.match(r"^backend/tests/unit/test_[^/]+\.py$", path):
            if (backend / path.removeprefix("backend/")).exists():
                s.backend_targets.append(path.removeprefix("backend/"))
            continue
        m = FRONTEND_FOLDER.match(path) or FRONTEND_TEST.match(path)
        if m:
            s.frontend_targets.append(m.group(1))
            continue
        s.full()
        break
    if s.backend == "quick":
        s.backend_targets += backend_cross_tests(backend)
    if s.frontend == "quick":
        s.frontend_targets += frontend_cross_tests(frontend)
    return s


def changed_files(base: str, head: str = "HEAD") -> list[str]:
    out = subprocess.run(
        ["git", "diff", "--name-only", f"{base}...{head}"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [line for line in out.splitlines() if line.strip()]


def main(argv: list[str]) -> int:
    if not argv or len(argv) > 2:
        print(__doc__)
        return 2
    scope = scope_for(changed_files(*argv))
    outputs = scope.outputs()
    target = os.environ.get("GITHUB_OUTPUT")
    if target:
        with open(target, "a", encoding="utf-8") as fh:
            fh.writelines(f"{key}={value}\n" for key, value in outputs.items())
    for key, value in outputs.items():
        shown = (
            value
            if len(value) < 300
            else f"{value[:300]}… ({len(value.split())} paths)"
        )
        print(f"{key}: {shown}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
