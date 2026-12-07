"""The CI quarantine list stays honest (AUD-011).

tests/known_failures.txt lets suites that were never run in CI start running
without going red on the failures they already had. Each entry has to name a
test file that exists and say what it fails on, so the list cannot quietly
collect stale or unexplained lines, and the plugin has to mark exactly the
listed tests.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import _known_failures

BACKEND = Path(__file__).resolve().parents[2]


def test_every_entry_names_an_existing_test_and_a_reason() -> None:
    entries = _known_failures.load()
    assert entries, "the list is empty: delete it and the -p option instead"
    for node, entry in entries.items():
        path = node.split("::", 1)[0]
        assert (BACKEND / path).is_file(), f"{node}: no such test file"
        assert "::" in node, f"{node}: name a test, not a whole file"
        assert len(entry.reason) >= 10, f"{node}: say what it fails on"


def test_no_entry_is_listed_twice() -> None:
    nodes = [
        line.split("  # ", 1)[0].lstrip("~").strip()
        for line in _known_failures.LIST.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    assert len(nodes) == len(set(nodes))


def test_only_listed_tests_are_marked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    listed = tmp_path / "known_failures.txt"
    listed.write_text(
        "# comment\n"
        "tests/x/test_a.py::test_one  # fails on purpose for this test\n"
        "~tests/x/test_a.py::test_two  # passes and fails by itself\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(_known_failures, "LIST", listed)

    class Item(SimpleNamespace):
        def add_marker(self, marker) -> None:
            self.markers.append(marker)

    items = [
        Item(nodeid=n, markers=[])
        for n in ("tests/x/test_a.py::test_one", "tests/x/test_a.py::test_two", "tests/x/test_a.py::test_three")
    ]
    _known_failures.pytest_collection_modifyitems(None, items)  # type: ignore[arg-type]

    one, two, three = items
    assert [m.kwargs["strict"] for m in one.markers] == [True]
    assert [m.kwargs["strict"] for m in two.markers] == [False]
    assert three.markers == []
