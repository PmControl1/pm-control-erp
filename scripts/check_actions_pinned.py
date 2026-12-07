"""Check every GitHub Action in the active workflows is pinned to a commit SHA.

A tag (``actions/checkout@v7``) can be moved by whoever controls the action's
repository, and the next run executes whatever it now points at, with this
repository's token. A full 40-character commit SHA cannot be moved (AUD-013).
The version stays readable in a trailing comment (``@<sha> # v7.0.1``), which is
also what Dependabot reads to propose an update.

Local actions (``./path``) and Docker images pinned by digest are allowed.
Exit 0 when every ``uses:`` is pinned, 1 otherwise.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"

USES = re.compile(r"^\s*(?:-\s+)?uses:\s*(?P<ref>[^\s#]+)\s*(?:#\s*(?P<comment>.*))?$")
SHA = re.compile(r"@[0-9a-f]{40}$")
DIGEST = re.compile(r"^docker://.+@sha256:[0-9a-f]{64}$")


def unpinned(text: str) -> list[tuple[int, str]]:
    """``(line number, reference)`` for each ``uses:`` that is not pinned."""
    found = []
    for number, line in enumerate(text.splitlines(), start=1):
        match = USES.match(line)
        if not match:
            continue
        ref = match.group("ref").strip("'\"")
        if ref.startswith("./") or DIGEST.match(ref) or SHA.search(ref):
            continue
        found.append((number, ref))
    return found


def self_test() -> bool:
    sample = "\n".join(
        [
            "      - uses: actions/checkout@v7",
            "      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1",
            "        uses: ./.github/actions/local",
            "      - uses: docker://alpine@sha256:" + "a" * 64,
            "      - uses: docker://alpine:3",
            "        uses: github/codeql-action/init@main",
        ]
    )
    return [ref for _, ref in unpinned(sample)] == [
        "actions/checkout@v7",
        "docker://alpine:3",
        "github/codeql-action/init@main",
    ]


def main(argv: list[str]) -> int:
    if not self_test():
        print("SELF-TEST FAILED: the pin check no longer tells a tag from a SHA")
        return 2
    if "--self-test" in argv:
        print("self-test OK: tags and branches refused, SHAs, digests and local actions accepted")
        return 0
    problems = []
    files = sorted(WORKFLOWS.glob("*.yml")) + sorted(WORKFLOWS.glob("*.yaml"))
    for path in files:
        for number, ref in unpinned(path.read_text(encoding="utf-8")):
            problems.append(f"{path.relative_to(ROOT)}:{number}: {ref}")
    if problems:
        print("Actions not pinned to a commit SHA:")
        for problem in problems:
            print(f"  {problem}")
        print("\nPin each to its full SHA with the version in a comment: uses: owner/action@<40 hex> # vX.Y.Z")
        return 1
    print(f"actions pinned: every uses: in {len(files)} workflow file(s) names a commit SHA")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
