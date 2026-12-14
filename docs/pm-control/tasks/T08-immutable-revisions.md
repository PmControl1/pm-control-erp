# T08 · Immutable revisions and extraction runs

**Phase C** · depends on: T07 · also read: nothing beyond [CORE.md](../CORE.md) · branch `pm/T08-immutable-revisions`

**Goal:** no result can ever point at the wrong bytes (R4).

**Where:**
- `backend/app/modules/documents/service.py`, revision upload (lines 1073–1113). It changes the file path on the same document (lines 1079–1085), so `/documents/{id}/download` always serves the latest revision, and a failed version registration is only logged.
- `backend/app/modules/file_versions/models.py` (`FileVersion` has `checksum`, `storage_path`, `is_current`).
- `backend/app/modules/bim_hub/router.py`, create-model route (lines 2752–2853). It can return a model already stored on the document before checking the current bytes.

**Do:**
1. Create the module `pm_archive` and add it to the preset and the allowlist (T03a).
2. Revision upload registers the version in the same transaction. If registration fails, nothing is published.
3. Use a content-addressed storage key per revision (`revisions/<sha256[:2]>/<sha256>`). Use `FileVersion` as the revision record if its rows are immutable and carry the hash and the storage key; otherwise add `pm_revision`. Explain the choice in the PR.
4. **Revision routes:** `GET /pm-archive/revisions/{revision_id}/file` and a page-render route read the bytes from the revision's content-addressed key, never from the document's current path. Every PM screen and every search result opens revisions through them. Permission checks are the same as for the document.
5. Model creation looks up by (revision, content hash), never by document alone.
6. `pm_extraction_run`: revision, extractor and version, options hash, status, error. It is unique on (revision, extractor, version, options hash).
   - Retrying the same key reuses the result.
   - Publishing requires the run to still be current for its revision.
7. `pm_field_evidence`: run, target record and field, raw text, normalised value, page, box, method, confidence, confirmed by and at, superseded by.
8. Mark legacy models without a proven revision link "source revision unknown".

**Acceptance:**
- B then C uploaded at the same path: B stays openable through its revision route with B's hash, and C gets its own run and model.
- A duplicate job produces one result.
- A late result for B cannot replace C's.
- A user who cannot open the document gets 403 on its revision routes.
