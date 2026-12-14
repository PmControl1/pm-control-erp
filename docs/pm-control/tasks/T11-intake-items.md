# T11 · Intake items, folder source and upload

**Phase C** · depends on: T10 · also read: nothing beyond [CORE.md](../CORE.md) · branch `pm/T11-intake-items`

**Goal:** files arrive, are stored once, and wait safely until filed, with or without a project.

**Where:**
- new module `pm_intake`;
- `backend/app/modules/connectors/service.py`: `MAX_FILES_PER_SYNC = 2000` (line 50), `MAX_HASH_BYTES = 8 MiB` (line 51), the size signature (around lines 150–155), the scan cap (around line 191), `sync_source` (line 279);
- `documents/models.py`: `project_id` is `NOT NULL`, which is why intake items exist.

**Do:**
1. **`pm_intake_batch`:** source, sender (user), received at, status.
2. **`pm_intake_item`:** batch, original name, content hash, storage key, page count, status (received, processing, filed, review, failed), resulting documents.
   - Bytes are stored by hash before any document exists.
   - Items without a project are visible only to the sender and admins.
3. **Folder connector fixes:**
   - Stream a full SHA-256 for every file.
   - Replace the 2,000-file cap with resumable batches and a stored cursor.
   - Reconcile counts: seen, imported, unchanged, failed.
   - Key known files by (source, relative path). The same hash is skipped; a new hash becomes a new revision through T08.
4. **In-app upload:** several files at once, which become one batch.
5. **Unreadable files** become review items.
6. Add `pm_intake` to the preset and the allowlist (T03a).

**Acceptance:**
- All 2,001 files are imported over successive runs.
- Both equal-size 9 MiB files are imported.
- The same-path replacement becomes revision 2.
- An item without a project is invisible to another staff user.
