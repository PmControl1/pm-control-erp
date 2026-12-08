"""Demo data names nobody real (AUD-114, AUD-115).

The demo seeds had been given invented firms with ``.example`` mailboxes, but
kept the original telephone numbers: some are real head offices, and a demo
that prints them invites calls to companies that never agreed to be in it. A
few mailboxes still used live ``.de`` / ``.co.uk`` domains, and one client was
a name a real Berlin housing company could answer to.

The showcase snapshot, which nothing loaded, carried another developer's
home-folder paths and a retired demo mailbox; it is deleted, and tracked dev
scripts take such folders from the environment instead.

Mailboxes must be ``.example`` (RFC 2606) or one of the demo-account domains;
telephone numbers must be in a range set aside for fiction, or plainly made up.
"""

from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
SEEDS = [
    BACKEND / "app/core/demo_projects.py",
    *sorted((BACKEND / "app/core/demo_packs").glob("*.py")),
    *sorted((BACKEND / "app/scripts").glob("seed_*.py")),
]

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
#: The seeded demo accounts' own domains (off in production, SEED_DEMO=false).
DEMO_ACCOUNT_DOMAINS = {"openconstructionerp.com", "openestimate.io", "openestimator.io"}
PHONE = re.compile(r"^\+\d{1,3}[ \d()/-]{6,18}$")
FICTIONAL_PHONE = (
    re.compile(r"^\+44 20 7946 0\d{3}$"),  # Ofcom: 020 7946 0000-0999 is for drama
    re.compile(r"^\+44 121 496 0\d{3}$"),
    re.compile(r"^\+1 \d{3} 555 01\d{2}$"),  # 555-0100..0199 are fictional
    re.compile(r"^\+33 1 99 00 \d{2} \d{2}$"),  # ARCEP sets 01 99 00 xx xx aside
    re.compile(r"^\+49 30 12345\d{3}$"),  # plainly made up
    re.compile(r"^\+971 4 000 \d{4}$"),
)


def _strings(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [
        (node.lineno, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]


def test_seed_mailboxes_are_reserved_or_demo_account_domains() -> None:
    offending = []
    for path in SEEDS:
        for lineno, value in _strings(path):
            for match in EMAIL.finditer(value):
                domain = match.group(1).lower()
                if domain.endswith(".example") or domain in DEMO_ACCOUNT_DOMAINS:
                    continue
                if domain in {"example.com", "example.org", "example.net"}:
                    continue
                offending.append(f"{path.relative_to(BACKEND)}:{lineno}: {match.group(0)}")
    assert offending == [], "\n".join(offending)


def test_seed_telephone_numbers_are_fictional() -> None:
    offending = []
    for path in SEEDS:
        for lineno, value in _strings(path):
            if PHONE.match(value) and not any(p.match(value) for p in FICTIONAL_PHONE):
                offending.append(f"{path.relative_to(BACKEND)}:{lineno}: {value}")
    assert offending == [], "\n".join(offending)


def test_no_seed_names_the_real_berlin_housing_client() -> None:
    for path in SEEDS:
        assert "Berliner Wohnungsbaugesellschaft" not in path.read_text(encoding="utf-8"), path


def test_no_tracked_file_carries_a_developers_home_folder() -> None:
    # Copyright lines and synthetic test paths (C:\\Users\\synthetic) are fine;
    # a real person's home folder in a committed path is not.
    listed = subprocess.run(
        ["git", "grep", "-l", "-I", "-E", r"Users[\\/]+Artem Boiko"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert listed.stdout.strip() == "", listed.stdout


def test_the_unused_showcase_snapshot_is_gone() -> None:
    assert not (BACKEND / "app/scripts/showcase_snapshot.json.gz").exists()
