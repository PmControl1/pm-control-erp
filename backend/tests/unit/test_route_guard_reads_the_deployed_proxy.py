"""scripts/check_app_route_allowlist.py checks the proxy this repository deploys.

The guard used to compare the app's routes only against a mirror of the
upstream project's public proxy, which this deployment does not run. It now
reads ``deploy/pmpm/Caddyfile``: a proxy that forwards every path has no
allowlist to drift, a proxy with an ``@apparoute`` allowlist is compared, and a
proxy whose split cannot be read fails rather than passing on a guess.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT_PATH = REPO_ROOT / "scripts" / "check_app_route_allowlist.py"


@pytest.fixture(scope="module")
def guard() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_app_route_allowlist", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FORWARD_ALL = """\
{
\temail {$PMPM_ACME_EMAIL}
}
{$PMPM_DOMAIN} {
\tencode zstd gzip
\t# a comment that mentions try_files must not count
\treverse_proxy app:8080 {
\t\ttransport http {
\t\t\tread_timeout 10m
\t\t}
\t}
}
"""

WITH_ALLOWLIST = """\
example.test {
\t@apparoute {
\t\tpath_regexp ^/(projects|boq|supervision)(/|$)
\t}
\treverse_proxy @apparoute app:8080
\troot * /srv/site
\ttry_files {path} /404.html
\tfile_server
}
"""


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "Caddyfile"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_deployed_caddyfile_forwards_every_path(guard: ModuleType) -> None:
    assert guard.DEPLOYED_CADDYFILE == REPO_ROOT / "deploy" / "pmpm" / "Caddyfile"
    assert guard.deployed_proxy(guard.DEPLOYED_CADDYFILE) is None


def test_a_proxy_that_forwards_every_path_has_nothing_to_drift(guard: ModuleType, tmp_path: Path) -> None:
    assert guard.deployed_proxy(_write(tmp_path, FORWARD_ALL)) is None


def test_an_allowlist_in_the_deployed_proxy_is_read(guard: ModuleType, tmp_path: Path) -> None:
    assert guard.deployed_proxy(_write(tmp_path, WITH_ALLOWLIST)) == {"projects", "boq", "supervision"}


@pytest.mark.parametrize(
    "text",
    [
        "example.test {\n\troot * /srv/site\n\tfile_server\n\treverse_proxy app:8080\n}\n",
        "example.test {\n\ttry_files {path} /index.html\n\treverse_proxy app:8080\n}\n",
        "example.test {\n\thandle /api/* {\n\t\treverse_proxy app:8080\n\t}\n}\n",
        "example.test {\n\treverse_proxy /api/* app:8080\n}\n",
        'example.test {\n\trespond "maintenance" 503\n}\n',
    ],
    ids=["static-root", "try-files", "scoped-handle", "scoped-proxy", "no-proxy"],
)
def test_a_proxy_whose_split_cannot_be_read_fails(guard: ModuleType, tmp_path: Path, text: str) -> None:
    """Control: anything short of 'every path to the app' needs an allowlist to compare."""
    with pytest.raises(SystemExit) as stopped:
        guard.deployed_proxy(_write(tmp_path, text))
    assert stopped.value.code == 2


def test_the_default_run_passes_on_this_tree(guard: ModuleType) -> None:
    assert guard.main([]) == 0


def test_a_deployed_allowlist_short_of_the_routes_fails(
    guard: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Control: once the deployed proxy has an allowlist, a missing route is drift."""
    monkeypatch.setattr(guard, "DEPLOYED_CADDYFILE", _write(tmp_path, WITH_ALLOWLIST))
    assert guard.main([]) == 1
