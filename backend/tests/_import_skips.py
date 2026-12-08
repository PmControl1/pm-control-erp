"""Fail the run when a test skipped only because a package was not installed (AUD-063).

CI installs ``.[dev]``. A test that calls ``pytest.importorskip("x")`` for a
package outside that set skips in CI on every push, and a skip reads as green:
76 backend tests were skipping that way, the Qdrant adapter suite among them,
and nobody could tell whether they still passed. Their packages are now in the
``dev`` extra, and this plugin keeps it that way.

The rule, for a run loaded with ``-p tests._import_skips``:

* a skip with pytest's own ``could not import 'x'`` message fails the run,
  unless ``x`` is in :data:`LEFT_OUT`;
* a skip that names its reason, ``pytest.importorskip("x", reason="needs the
  [semantic] extra")``, is a decision someone wrote down and is left alone.

So a new test that needs a package either gets it into the ``dev`` extra, or
says in its skip reason which extra it needs and why CI goes without it.

Loaded explicitly by CI, so a local run without the extras still skips.
"""

from __future__ import annotations

import re

import pytest

#: Top-level packages CI leaves out on purpose, and why.
LEFT_OUT: dict[str, str] = {
    "sentence_transformers": "the [semantic-encoder] extra pulls in torch, too heavy for every shard",
    "torch": "the [semantic-encoder] and [cv] stacks, too heavy for every shard",
    "ultralytics": "the [cv] extra, too heavy for every shard",
    "celery": "the [server] extra; the PostgreSQL lane installs .[dev,server] and runs these",
}

_DEFAULT_REASON = re.compile(r"could not import '([\w.]+)'")

_found: list[tuple[str, str]] = []


def missing_package(reason: str) -> str | None:
    """The package a default ``importorskip`` message names, unless CI leaves it out."""
    match = _DEFAULT_REASON.search(reason)
    if match is None:
        return None
    package = match.group(1)
    return None if package.split(".")[0] in LEFT_OUT else package


def _reason(report: pytest.CollectReport | pytest.TestReport) -> str:
    longrepr = report.longrepr
    if isinstance(longrepr, tuple) and len(longrepr) == 3:
        return str(longrepr[2])
    return str(longrepr or "")


def _record(report: pytest.CollectReport | pytest.TestReport) -> None:
    if report.skipped:
        package = missing_package(_reason(report))
        if package is not None:
            _found.append((report.nodeid, package))


def pytest_sessionstart(session: pytest.Session) -> None:
    _found.clear()


def pytest_collectreport(report: pytest.CollectReport) -> None:
    _record(report)


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if report.when == "setup" or report.when == "call":
        _record(report)


def pytest_terminal_summary(terminalreporter) -> None:  # type: ignore[no-untyped-def]
    if not _found:
        return
    terminalreporter.section("skipped because a package is not installed", sep="=", red=True)
    for node_id, package in _found:
        terminalreporter.line(f"{node_id}: no module {package!r}")
    terminalreporter.line(
        "Add the package to the dev extra in pyproject.toml, or give importorskip a reason "
        "naming the extra it needs (see tests/_import_skips.py)."
    )


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    # OK, or nothing collected when every module skipped: either way the run
    # would read as clean, and it is not.
    if _found and exitstatus in (pytest.ExitCode.OK, pytest.ExitCode.NO_TESTS_COLLECTED):
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
