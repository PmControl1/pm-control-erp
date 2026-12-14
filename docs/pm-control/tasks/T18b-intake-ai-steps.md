# T18b · Intake pipeline: model sorter and input

**Phase D** · depends on: T18a · also read: [evaluation.md](../evaluation.md) · branch `pm/T18b-intake-ai`

**Goal:** the model handles what the rules in T18a could not: unclear items, bundles, and fields the rules left empty or got wrong. The model returns forms; the app checks and writes (R6).

**Where:** `pm_intake/pipeline.py` (the sort and input slots from T18a); the Bedrock provider (T17), jobs `pm.sort` and `pm.input`.

**Do:**
1. **Sorter step.** For items the rules did not settle, the model returns a JSON list of documents, each with page ranges (bundles are split), type, project, contragent ЕИК, activity, related document references (invoice → act, payment → invoice) and confidence. The app validates the JSON against its schema before using it.
2. **Input step.** The model fills fields the rules left empty and, as a second read, fields that failed a T13 check, using text and page images. Every value must pass the evidence check (R5).
3. Model output then goes through T18a's checks, archive filing and commercial-record rules unchanged. Archive filing from a model-sorted item also requires its confidence to be at or above a threshold.
4. **Corrections** made in review are stored as examples and added to prompts for the same contragent or folder.
5. **Model choice** per job follows evaluation.md 8.2: start on Opus 5.5; a job moves to a smaller model only if it matches Opus on every target for that job.

**Evaluation:** `scripts/pm/eval_intake.py` runs the synthetic set in CI with a mocked model. With `PM_EVAL_REAL_MODEL=1` and `PM_EVAL_PRIVATE_SET`, it reports, per document type and per model:
- the share filed automatically;
- archive filing precision (project, contragent, type and links all right);
- commercial auto-confirmation precision in shadow (activity and every amount right) and the auto-confirmation rate;
- cost per document.

**Acceptance:**
- Mocked tests for every step.
- The scanned bundle is split into three documents, linked act → invoice → payment.
- A misread amount from the model fails the evidence check and goes to review.
- Model output that fails its JSON schema is rejected and the item goes to review.
- No path writes to the database from model output without the checks.
