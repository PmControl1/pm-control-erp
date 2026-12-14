# T02 · Synthetic fixture generator

**Phase A** · depends on: T01 · also read: [budget-rules.md](../budget-rules.md) (6.4), [evaluation.md](../evaluation.md) (8.1) · branch `pm/T02-synthetic-fixtures`

**Goal:** one deterministic generator that every later test uses, with no real data (R1).

**Where:** new `backend/tests/fixtures/pm_synthetic/` and `scripts/pm/make_synthetic_set.py`.

**Do:** generate from a seed:
1. An invented activity catalogue (for example `01 Проектиране`, `02 Конструкция`, `02.1 Подземна част`, `03.2 ОВК`).
2. Three projects with area entries (РЗП, garage, ground floor, offices, roof, landscaping) and invented contragents with valid-checksum ЕИК numbers.
3. Two reference projects, with areas and rates only.
4. Budgets in two versions (one draft, one approved) with several lines per activity and area-linked bases.
5. Every case in budget rules 6.4 (cases 1–25), with its expected results. Include contracts in both certification modes, payments recorded gross with their settlements or VAT treatment, and opening positions.
6. Documents rendered as files:
   - digital PDFs in Bulgarian;
   - a PDF whose page 2 is a scanned image containing `FACADE-731` and `17 март 2027 г.`;
   - one scanned bundle containing an Акт 19, its invoice and a payment order (gross amount only);
   - a bilingual invoice with space thousands separators (`12 300,00`);
   - a КСС `.xlsx`, an XML e-invoice, a PDF with a ruled table;
   - an `.eml` with three attachments.
7. The correct text of every scanned page, for measuring OCR (8.2).
8. Reuse `backend/app/core/bulgarian_demo_drawings.py` for DXF/IFC cases.
9. An intake file tree: 2,001 small files; two different 9 MiB files of identical size; one file replaced at the same path.
10. Question sets with expected answers, for:
    - Find: at least 60 queries with document and page;
    - Ask content: at least 60 questions with answer and page;
    - Ask unsupported: at least 20 questions whose answer is not in the documents;
    - Ask numeric: at least 20 questions whose answer comes from the budget rules.
11. Expected results for everything as JSON, written next to the generated files.

**Acceptance:**
- Generating twice with the same seed gives byte-identical files.
- A test asserts that no generated string matches a denylist file kept outside the repo (path from an environment variable; skipped in CI when unset).
