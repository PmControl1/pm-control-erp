# T21 · Safe КСС links, honest comparisons, quantity questions

**Phase E** · depends on: T20 · also read: nothing beyond [CORE.md](../CORE.md) · branch `pm/T21-kss-links`

**Goal:** quantity checks that never edit a priced bill (R3), comparisons that state what they checked, and quantity questions in Ask.

**Where:**
- `backend/app/modules/bim_hub/service.py`: `_sync_boq_quantity_from_links` (defined at line 2883) sets a position's quantity and total. At commit `8d29f02` it is called from link creation (line 2736) and two more paths (lines 2815 and 2840). Find every caller.
- `backend/app/modules/boq/router.py`: a second set of link routes already exists: `POST /positions/{id}/quantity-links/` (line 3026), `POST /boqs/{id}/quantity-links/refresh/` (review only, line 3095) and `POST /boqs/{id}/quantity-links/apply/` (confirm, line 3118).
- Model comparison in `bim_hub/service.py` (lines 4261–4390) reads at most 50,000 elements per model, ignores the totals and keys elements by `stable_id` in a dict, so duplicates collapse.
- Change review: `backend/app/modules/boq/change_review.py`.

**Do:**
1. **One link path.** Audit both the `bim_hub` and the `boq` link paths and make them one. Reuse the existing refresh → apply flow if it can meet the rules below; do not build a parallel proposal table next to it. Explain the result in the PR.
2. **Links:** creating a link records a quantity proposal (old against new) and never calls the write path.
3. **Acceptance endpoint:** an authorised estimator rechecks the bill version and the old value, applies the change once, and an audit record is written. A concurrent edit reopens review.
4. **Comparison:**
   - Read complete snapshots in a stable order and reconcile both totals.
   - Flag missing, duplicate or regenerated IDs.
   - Compare storey, discipline, reference, material, quantity basis and geometry explicitly.
   - Report each element as changed, unchanged in the checked fields, incomplete or incompatible.
   - Cache by both runs and the algorithm version.
5. **Capabilities:** each model run publishes the capabilities it supports: counts, quantities, properties, geometry.
6. **`get_quantities`:** add it to Ask (model run, element type, storey, material, measure). It returns quantities from one approved model only, names unavailable fields, and never stretches a partial quantity into a building total.

**Acceptance (the repo's synthetic block A demo):**
- Identical models → all unchanged.
- One quantity change → one modified.
- A storey-only change → modified.
- A change at element 50,001 → detected.
- Duplicate IDs are flagged.
- The same design through two importers → incompatible, not "283 modified".
- Creating a link through either route leaves the КСС line's quantity, rate and total unchanged.
- `get_quantities` refuses a capability the run does not have.
