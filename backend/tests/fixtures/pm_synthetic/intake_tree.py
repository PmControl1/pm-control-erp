"""Deterministic intake file tree generator (T02 requirement 9).

Produces:
- 2,001 small files across deterministic subdirectories (testing cursor pagination
  and batch ingestion beyond the 2,000-item boundary);
- Two distinct 9 MiB (9,437,184-byte) files of identical byte size but different
  content and SHA-256 digests (testing content-hash vs size deduplication and
  chunked hashing);
- One file replaced at the exact same relative path: ``intake_tree/replaceable/progress_report.pdf``
  starts at revision 1, while both revision 1 and revision 2 payloads are staged
  in ``intake_replacements/`` and :func:`apply_intake_replacement` applies rev 2
  in place for immutable-revision (R4) ingestion tests.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Any

from tests.fixtures.pm_synthetic.rng import deterministic_uuid, sha256_bytes

SMALL_FILE_COUNT = 2001
LARGE_FILE_SIZE_BYTES = 9 * 1024 * 1024  # 9,437,184 bytes (exact 9 MiB)
_SUBDIR_BUCKETS = 20


def _build_exact_size_blob(*, seed: int, label: str, size_bytes: int) -> bytes:
    """Build a fast, deterministic, ASCII-safe binary blob of exact ``size_bytes``."""
    block_size = 65536
    chunks: list[bytes] = []
    remaining = size_bytes
    chunk_idx = 0
    while remaining > 0:
        digest = hashlib.sha256(f"{seed}:{label}:{chunk_idx}".encode()).hexdigest()
        header = f"PM-SYN-BLOB|{label}|SEED={seed}|CHUNK={chunk_idx:04d}|DIGEST={digest}\n".encode("ascii")
        take = min(block_size, remaining)
        if take <= len(header):
            chunks.append(header[:take])
        else:
            # Repeat a clean deterministic pattern derived from the chunk digest.
            pattern = (f"{digest}\n").encode("ascii")
            body_len = take - len(header)
            reps = (body_len // len(pattern)) + 1
            chunks.append(header + (pattern * reps)[:body_len])
        remaining -= take
        chunk_idx += 1
    result = b"".join(chunks)
    assert len(result) == size_bytes
    return result


def generate_intake_tree(*, seed: int, output_dir: Path) -> dict[str, Any]:
    """Materialize the deterministic intake file tree under ``output_dir/intake_tree``."""
    intake_root = output_dir / "intake_tree"
    small_root = intake_root / "small_batch"
    large_root = intake_root / "large_identical_size"
    replaceable_root = intake_root / "replaceable"
    staging_root = output_dir / "intake_replacements"

    for directory in (small_root, large_root, replaceable_root, staging_root):
        directory.mkdir(parents=True, exist_ok=True)

    # 1. 2,001 small deterministic files across 20 buckets.
    for bucket in range(_SUBDIR_BUCKETS):
        (small_root / f"dir_{bucket:02d}").mkdir(parents=True, exist_ok=True)

    small_relpaths: list[str] = []
    small_first_sha = ""
    small_last_sha = ""
    small_total_bytes = 0
    small_manifest_hasher = hashlib.sha256()

    for idx in range(1, SMALL_FILE_COUNT + 1):
        bucket = (idx - 1) % _SUBDIR_BUCKETS
        rel = f"intake_tree/small_batch/dir_{bucket:02d}/item_{idx:04d}.txt"
        token = deterministic_uuid(seed, "intake_small", str(idx))
        payload = (
            f"PM-SYNTHETIC-INTAKE-ITEM\nseed={seed}\nindex={idx:04d}\nbucket={bucket:02d}\nid={token}\n"
        ).encode()
        (output_dir / rel).write_bytes(payload)
        digest = sha256_bytes(payload)
        small_relpaths.append(rel)
        small_total_bytes += len(payload)
        small_manifest_hasher.update(f"{rel}:{digest}\n".encode("ascii"))
        if idx == 1:
            small_first_sha = digest
        if idx == SMALL_FILE_COUNT:
            small_last_sha = digest

    # 2. Two different 9 MiB files of identical byte size.
    blob_a = _build_exact_size_blob(seed=seed, label="ALPHA-9MIB", size_bytes=LARGE_FILE_SIZE_BYTES)
    blob_b = _build_exact_size_blob(seed=seed, label="BETA-9MIB", size_bytes=LARGE_FILE_SIZE_BYTES)
    large_a_rel = "intake_tree/large_identical_size/blob_alpha_9mib.bin"
    large_b_rel = "intake_tree/large_identical_size/blob_beta_9mib.bin"
    (output_dir / large_a_rel).write_bytes(blob_a)
    (output_dir / large_b_rel).write_bytes(blob_b)
    large_a_sha = sha256_bytes(blob_a)
    large_b_sha = sha256_bytes(blob_b)
    assert large_a_sha != large_b_sha

    # 3. One file replaced at the exact same relative path (v1 live, v1 & v2 staged).
    target_rel = "intake_tree/replaceable/status_note.txt"
    v1_stage_rel = "intake_replacements/status_note_v1.txt"
    v2_stage_rel = "intake_replacements/status_note_v2.txt"

    v1_bytes = (
        f"Синтетична бележка за прогрес — Ревизия 1\n"
        f"Обект: PRJ-SYN-01\n"
        f"Код на ревизия: REV-01\n"
        f"Идентификатор: {deterministic_uuid(seed, 'replaceable', 'v1')}\n"
        f"Отчетен процент на завършеност: 32%\n"
    ).encode()
    v2_bytes = (
        f"Синтетична бележка за прогрес — Ревизия 2 (заменена на същия път)\n"
        f"Обект: PRJ-SYN-01\n"
        f"Код на ревизия: REV-02\n"
        f"Идентификатор: {deterministic_uuid(seed, 'replaceable', 'v2')}\n"
        f"Отчетен процент на завършеност: 47%\n"
    ).encode()

    (output_dir / target_rel).write_bytes(v1_bytes)
    (output_dir / v1_stage_rel).write_bytes(v1_bytes)
    (output_dir / v2_stage_rel).write_bytes(v2_bytes)

    return {
        "intake_root_relpath": "intake_tree",
        "total_live_files": SMALL_FILE_COUNT + 2 + 1,
        "small_files": {
            "count": SMALL_FILE_COUNT,
            "subdir_buckets": _SUBDIR_BUCKETS,
            "total_bytes": small_total_bytes,
            "first_relpath": small_relpaths[0],
            "first_sha256": small_first_sha,
            "last_relpath": small_relpaths[-1],
            "last_sha256": small_last_sha,
            "combined_listing_sha256": small_manifest_hasher.hexdigest(),
        },
        "large_identical_size_files": [
            {
                "relpath": large_a_rel,
                "size_bytes": LARGE_FILE_SIZE_BYTES,
                "sha256": large_a_sha,
            },
            {
                "relpath": large_b_rel,
                "size_bytes": LARGE_FILE_SIZE_BYTES,
                "sha256": large_b_sha,
            },
        ],
        "replaced_file": {
            "target_relpath": target_rel,
            "initial_version": 1,
            "v1": {
                "staged_relpath": v1_stage_rel,
                "size_bytes": len(v1_bytes),
                "sha256": sha256_bytes(v1_bytes),
            },
            "v2": {
                "staged_relpath": v2_stage_rel,
                "size_bytes": len(v2_bytes),
                "sha256": sha256_bytes(v2_bytes),
            },
        },
    }


def apply_intake_replacement(output_dir: Path, *, version: int = 2) -> Path:
    """Replace ``intake_tree/replaceable/status_note.txt`` in place with revision 1 or 2."""
    if version not in (1, 2):
        raise ValueError(f"version must be 1 or 2, got {version!r}")
    src = output_dir / "intake_replacements" / f"status_note_v{version}.txt"
    dst = output_dir / "intake_tree" / "replaceable" / "status_note.txt"
    shutil.copyfile(src, dst)
    return dst
