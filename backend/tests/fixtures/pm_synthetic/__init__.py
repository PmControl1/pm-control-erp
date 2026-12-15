"""Deterministic synthetic fixture generator for PM Control (T02, R1).

Public entry points for downstream tests (T04a–T22) and ``scripts/pm/make_synthetic_set.py``.
"""

from __future__ import annotations

from tests.fixtures.pm_synthetic.denylist import (
    DENYLIST_ENV_VAR,
    DenylistMatch,
    load_denylist_terms,
    scan_directory_for_denylist,
)
from tests.fixtures.pm_synthetic.generator import (
    build_structured_dataset,
    collect_tree_digests,
    generate_synthetic_set,
)
from tests.fixtures.pm_synthetic.intake_tree import (
    LARGE_FILE_SIZE_BYTES,
    SMALL_FILE_COUNT,
    apply_intake_replacement,
)
from tests.fixtures.pm_synthetic.rng import DEFAULT_SEED, SCHEMA_VERSION

__all__ = [
    "DEFAULT_SEED",
    "DENYLIST_ENV_VAR",
    "LARGE_FILE_SIZE_BYTES",
    "SCHEMA_VERSION",
    "SMALL_FILE_COUNT",
    "DenylistMatch",
    "apply_intake_replacement",
    "build_structured_dataset",
    "collect_tree_digests",
    "generate_synthetic_set",
    "load_denylist_terms",
    "scan_directory_for_denylist",
]
