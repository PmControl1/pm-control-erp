"""Quarantine for tests that fail on main today (AUD-011).

CI used to run ``tests/unit`` alone. The other suites (``tests/modules``,
``tests/pg``, the tests beside the code under ``app/``) never ran, so tests
there went red without anyone seeing it. They now run on every push. The ones
that were already failing when they were switched on are listed in
``known_failures.txt`` with the reason, and run as expected failures instead
of being skipped or deleted:

* a listed test that fails is reported as ``xfail`` and does not fail the run;
* a listed test that passes fails the run (``strict``), so a fix cannot land
  without taking its entry off the list. The list can only shrink;
* an entry starting with ``~`` is known to pass and fail by itself (it depends
  on order or timing); it is reported either way and never fails the run.

Everything not on the list is required to pass, which is the point: the
thousands of tests in those suites that do pass are guarded from today.

Loaded explicitly by CI (``-p tests._known_failures``), so a local run of a
single file shows the real result.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

LIST = Path(__file__).with_name("known_failures.txt")


@dataclass(frozen=True)
class KnownFailure:
    node_id: str
    reason: str
    flaky: bool


def load(path: Path | None = None) -> dict[str, KnownFailure]:
    """The quarantine, by pytest node id (relative to ``backend/``)."""
    entries: dict[str, KnownFailure] = {}
    for raw in (path or LIST).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        node, _, reason = line.partition("  # ")
        node = node.strip()
        flaky = node.startswith("~")
        node = node.lstrip("~").strip()
        entries[node] = KnownFailure(node_id=node, reason=reason.strip(), flaky=flaky)
    return entries


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:  # noqa: ARG001
    known = load()
    for item in items:
        entry = known.get(item.nodeid)
        if entry is None:
            continue
        item.add_marker(
            pytest.mark.xfail(
                reason=f"known failure (backend/tests/known_failures.txt): {entry.reason}",
                strict=not entry.flaky,
                run=True,
            )
        )
