# T12 · Bulgarian OCR and the page index

**Phase C** · depends on: T11 · also read: [evaluation.md](../evaluation.md) (8.2) · branch `pm/T12-ocr-page-index`

**Goal:** every page searchable, with page numbers, and tables kept as rows. OCR quality is measured, so a better engine can replace Tesseract later.

**Where:**
- `backend/app/modules/file_search/extractors.py` (lines 129–245: `pytesseract.image_to_string` without a language, and a document-wide text threshold);
- `file_search/events.py` (lines 89–90);
- `deploy/docker/Dockerfile.unified`.

**Do:**
1. **OCR:**
   - Take the language from a setting, default `bul+eng`.
   - Decide per page: OCR a page when its text layer is below a threshold or it is image-only.
   - Install `tesseract-ocr`, `tesseract-ocr-bul` and `tesseract-ocr-eng`, and expose the available languages on a status endpoint.
   - Put OCR behind one interface with the engine name as a setting, and record the engine and its version on every OCR'd page. Tesseract is the first engine. Later engines run in the models service (T14b).
2. **`scripts/pm/eval_ocr.py`:** character error rate per engine on the synthetic scanned pages (T02 step 7) and, with `PM_EVAL_PRIVATE_SET`, on real scans. Report it in the PR.
3. **`pm_page`** (in `pm_archive`): revision, page number, text, a `tsvector` (`simple`), a trigram index, and folded identifiers (Cyrillic and Latin look-alikes О/O, А/A, С/C, Е/E, Р/P, Х/X, К/K, М/M, Т/T, Н/H, В/B, used for matching only).
4. **`pm_chunk`:** page, ordinal, kind (`text`, `table_row`), text, header context.
   - Spreadsheet rows are stored with their column headers, for example `Код: 02.1 | Наименование: … | м-ка: м² | к-во: 1 250,00`.
   - Ruled PDF tables are extracted with pdfplumber into rows the same way.
5. **Jobs:** new revisions enqueue indexing through T10. Add a backfill command, which also re-OCRs pages when the engine setting changes.
6. **`pg_trgm` in CI:** check that every database CI uses has `pg_trgm`, including the embedded one in the `backend-pg` job. If one lacks it, guard the trigram index the same way T14b guards pgvector.

**Acceptance:**
- `FACADE-731` and `17 март 2027 г.` are found on page 2 of the mixed PDF.
- Each КСС row is one chunk with its headers.
- The ruled-table PDF gives one chunk per row.
- `eval_ocr.py` reports a character error rate for Tesseract on the synthetic scans.
- Every CI job is green.
