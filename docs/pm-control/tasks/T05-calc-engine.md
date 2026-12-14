# T05 · Calculation engine

**Phase B** · depends on: T04a · also read: [budget-rules.md](../budget-rules.md) (all of it) · branch `pm/T05-calc-engine`

**Goal:** the budget rules, implemented once and tested exhaustively.

**Where:** `pm_cost/calc.py` (pure functions over loaded rows, no database access) and `pm_cost/service.py` (loads rows, calls the engine).

**Do:**
1. Implement 6.2 and 6.3 as pure functions: per commitment (both certification modes, opening positions), per activity with roll-up, per budget line (draft versions on live areas, approved versions on their stored quantities), actual rates, cash flow.
2. Implement the derivation of a payment's net and VAT from its gross amount (6.1) as one function, used by every path that confirms a payment.
3. Implement the distribution of a commitment's unpaid, advance and retention to its activities (6.3) as one function, so it can change in one place if the director decides otherwise.
4. Every figure returns the IDs of the records behind it, so the screen can open them.
5. Write property tests:
   - parents equal the sum of their children;
   - activity figures for a commitment add up to the commitment's figures;
   - unpaid and advance never net across commitments;
   - forecast never depends on payments;
   - a payment's net + VAT always equals its gross.

**Acceptance:**
- All 25 cases in 6.4 pass, asserted against the T02 expected JSON.
- The property tests pass.
- A project with 5,000 records computes in under one second on staging.
