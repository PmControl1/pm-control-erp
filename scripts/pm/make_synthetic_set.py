#!/usr/bin/env python3
"""Generate the deterministic PM Control synthetic fixture set from a seed (T02).

Usage::

    python scripts/pm/make_synthetic_set.py --output ./tmp-synthetic-set
    python scripts/pm/make_synthetic_set.py --output ./tmp-synthetic-set --seed 20270317 --verify-determinism
    python scripts/pm/make_synthetic_set.py --output ./tmp-synthetic-set --denylist /path/to/denylist.txt
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_DIR = _REPO_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from tests.fixtures.pm_synthetic import (  # noqa: E402
    DEFAULT_SEED,
    DENYLIST_ENV_VAR,
    collect_tree_digests,
    generate_synthetic_set,
    load_denylist_terms,
    scan_directory_for_denylist,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate the deterministic PM Control synthetic fixture set (no real data, R1).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Destination directory for the generated synthetic fixture tree and expected JSON files.",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=DEFAULT_SEED,
        help=f"Deterministic integer seed (default: {DEFAULT_SEED}).",
    )
    parser.add_argument(
        "--no-intake-tree",
        action="store_true",
        help="Skip generating the 2,001 small files and two 9 MiB blobs in intake_tree/.",
    )
    parser.add_argument(
        "--verify-determinism",
        action="store_true",
        help="Generate a second copy in a temporary directory and assert every file is byte-identical.",
    )
    parser.add_argument(
        "--denylist",
        type=Path,
        default=None,
        help=f"Optional path to an external denylist file (falls back to ${DENYLIST_ENV_VAR} if set).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    include_intake = not args.no_intake_tree

    manifest = generate_synthetic_set(args.output, seed=args.seed, include_intake_tree=include_intake)

    if args.verify_determinism:
        with tempfile.TemporaryDirectory(prefix="pm-syn-verify-") as tmp:
            second_dir = Path(tmp) / "run2"
            generate_synthetic_set(second_dir, seed=args.seed, include_intake_tree=include_intake)
            first_digests = collect_tree_digests(args.output)
            second_digests = collect_tree_digests(second_dir)
            if first_digests != second_digests:
                diff_keys = sorted(
                    k for k in set(first_digests) | set(second_digests) if first_digests.get(k) != second_digests.get(k)
                )
                print(
                    f"ERROR: determinism check failed on {len(diff_keys)} file(s): {diff_keys[:10]}",
                    file=sys.stderr,
                )
                return 1

    denylist_path = args.denylist
    if denylist_path is None:
        env_val = os.environ.get(DENYLIST_ENV_VAR, "").strip()
        if env_val:
            denylist_path = Path(env_val)

    if denylist_path is not None:
        terms = load_denylist_terms(denylist_path)
        matches = scan_directory_for_denylist(args.output, terms)
        if matches:
            print(f"ERROR: found {len(matches)} denylist match(es):", file=sys.stderr)
            for m in matches[:20]:
                print(f"  {m.relpath} ({m.location}): matched denylist entry", file=sys.stderr)
            return 1

    print(
        json.dumps(
            {
                "output": str(args.output.resolve()),
                "seed": manifest["seed"],
                "counts": manifest["counts"],
                "determinism_verified": bool(args.verify_determinism),
                "denylist_checked": denylist_path is not None,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
