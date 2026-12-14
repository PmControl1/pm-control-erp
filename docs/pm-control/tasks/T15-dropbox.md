# T15 · Dropbox source (read-only)

**Phase C** · depends on: T14b · also read: nothing beyond [CORE.md](../CORE.md) · branch `pm/T15-dropbox`

**Goal:** documents arrive from the firm's Dropbox without anyone uploading them.

**Where:** `pm_intake`, a new source type built on the `connectors` patterns. Note `documents/folder_permissions_models.py` (lines 87–98) guards only six flat document categories; it is not a model for Dropbox folder trees.

**Do:**
1. A scoped Dropbox app with read-only file and metadata scopes. Never write to Dropbox.
2. A webhook with signature verification; `list_folder/continue` with a stored cursor.
3. Commit each change batch, its cursor and its intake items in one transaction.
4. Moves keep the same document (same provider file ID, new path). Deletes mark the source location deleted; documents and revisions stay. A cursor reset triggers a full rescan and reconciliation.
5. Folder-to-project mapping, set by an admin. Files outside mapped folders become intake items without a project.
6. **Access stays in PM Control.** Who may see a document is decided only by PM Control's rules (project membership, financials). Do not mirror Dropbox's per-person sharing. On a schedule, check that every mapped folder is still reachable by the integration account; if one is unshared or revoked, stop ingesting from it and raise a review item for an admin.
7. PM keeps its own copy of every processed revision.

**Acceptance (mocked Dropbox API):** new file, edit, move, delete, cursor reset, duplicate webhook, interrupted batch (no loss, no duplicate), and a mapped folder becoming unreachable (ingestion from it stops and an admin review item appears; documents already filed stay, with access decided by PM Control).
