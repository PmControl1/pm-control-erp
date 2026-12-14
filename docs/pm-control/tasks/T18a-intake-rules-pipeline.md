# T18a · Intake pipeline: rules, checks and filing

**Phase D** · depends on: T17 · also read: [budget-rules.md](../budget-rules.md) (6.1, 6.2), [evaluation.md](../evaluation.md) (8.3, 8.4) · branch `pm/T18a-intake-rules`

**Goal:** documents file themselves wherever rules and checks are enough; people handle only the unclear ones. This task builds the whole pipeline without a model. T18b adds the model steps into the same slots. The app checks and writes; nothing else does (R6).

**Where:** `pm_intake/pipeline.py`, one function per step, each run as a T10 job.

**Steps:**
1. **Read** each item:
   - text per page (T12);
   - DWG/DXF through `dwg_takeoff`, IFC through `bim_hub`, XML e-invoices through `einvoice`, which are trusted structured data.
2. **Sort by rules:** keywords for type (фактура, протокол, акт обр. 19, платежно нареждане, договор, анекс, оферта, КСС, чертеж); project from folder mapping, the email body or a contract number; contragent by ЕИК (`pm_contragent_eik`). An item the rules cannot sort, or a bundle with several documents, goes to review (T18b will handle these).
3. **Input by rules** (T13). Every value must pass the evidence check (R5).
4. **Check** with T13's checks plus:
   - the contract exists and is confirmed;
   - the contragent is known;
   - the allocation is resolvable (from the contract, or an explicit code on the document);
   - the related documents are consistent (act ↔ invoice ↔ payment amounts);
   - a payment's net can be derived from what it settles (budget rules 6.1).
5. **Archive filing** happens automatically when the archive checks pass (type, project, contragent, links). It creates the document (now with a project), its revision, links and evidence.
6. **Commercial records** (acts, invoices, payments with settlements):
   - are created `confirmed` only if auto-confirmation is switched on for that document type **and** the match is deterministic: confirmed contract, ЕИК match, every arithmetic check passed, and an unambiguous allocation (evaluation.md 8.4). Add the per-type setting, off by default;
   - otherwise they are created as `draft` and wait in За проверка as one-click confirmations (T19);
   - either way, record what auto-confirmation would have done, for the shadow record (8.4).
7. Anything else becomes a review item naming the failed checks.
8. **Never create** a new contragent, commitment or project automatically. Propose it in review.

**Evaluation:** `scripts/pm/eval_intake.py` runs the synthetic set in CI. With `PM_EVAL_PRIVATE_SET`, it reports per document type: the share filed automatically, archive filing precision, and the shadow precision of commercial auto-confirmation.

**Acceptance:**
- Tests for every step.
- A single invoice with a known contract and ЕИК is filed automatically; its invoice record is a draft while auto-confirmation is off, and `confirmed` with it on.
- With auto-confirmation on, a filed act with a deterministic match updates the budget screen; with an ambiguous allocation it stays a draft.
- The misread-amount case goes to review.
- The scanned three-document bundle goes to review (T18b splits it).
- No path writes a confirmed `pm_cost` record without passing every check.
