# T22 · Line-level commercial chain

**Phase E** · depends on: T21 · also read: [budget-rules.md](../budget-rules.md) · branch `pm/T22-line-level-chain`

**Goal:** remaining work per contract line, from cumulative quantities.

**Where:** `pm_cost`.

**Do:**
1. **`pm_commitment_line`:** commitment, description, activity, budget line (optional), unit, quantity, unit price.
2. **`pm_act_line`:** act, commitment line, cumulative quantity. The increment is the difference from the previous act.
3. **Remaining per line** = contract quantity − cumulative certified quantity, priced at the unit price. Where line data exists, the commitment's certified value is the sum of priced cumulative lines. The budget rules are otherwise unchanged.
4. **Actual rates per budget line** become available when commitment lines name budget lines (6.3).

**Acceptance:**
- Cumulative acts of 30,000 then 45,000 give a 15,000 increment.
- Line-level certified equals the act's cumulative value.
- Remaining work on the budget screen updates from line data.
- Zero postings.
