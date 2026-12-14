# T14a · Find: text and identifier search

**Phase C** · depends on: T13 · also read: [evaluation.md](../evaluation.md) · branch `pm/T14a-find-text`

**Goal:** fast, permission-checked search for codes, numbers and Bulgarian text, with the Търсене page. Meaning-based matching is added in T14b; this task builds everything it plugs into.

**Where:** `pm_archive`; `frontend/src/features/pm_search/` → **Търсене**, filling its T03b placeholder.

**Do:**
1. **Query:**
   - Run two retrievers: full-text (`simple`) and trigram on identifiers and folded identifiers.
   - Both run inside the same permission and filter predicate: project membership, financials (`can_see_financials`, T03a), project, activity, contragent, type and date.
   - Merge them with reciprocal rank fusion, written so T14b can add a third retriever and a reranker without changing callers.
2. **Results** are pages with snippets, opened at the page through the T08 revision routes.
3. **`scripts/pm/eval_search.py`:**
   - Reports hit@1 and hit@5 for full-text, and full-text + trigram, on the synthetic set and, with `PM_EVAL_PRIVATE_SET=<path>`, on the private set.
   - Measures Bulgarian word forms (фактура / фактури / фактурата).
   - Is built so T14b can add the hybrid configuration and model candidates to the same report.

**Acceptance:**
- `eval_search.py` reports the baseline on the synthetic set.
- `EXPLAIN ANALYZE` on 100,000 synthetic pages shows index use for project-scoped queries.
- A user never sees a snippet, count or result from a document they cannot open, or from a financial document without financials.
