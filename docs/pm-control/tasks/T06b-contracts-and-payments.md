# T06b · Договори и плащания, opening positions and cash flow

**Phase B** · depends on: T06a · also read: [budget-rules.md](../budget-rules.md) · branch `pm/T06b-contracts-payments`

**Goal:** one place for the commercial records behind the budget, entered by hand, plus monthly cash flow.

**Where:** the `pm_cost` router; `frontend/src/features/pm_commercial/` → **Договори и плащания**, filling its T03b placeholder. Cash flow goes on the Бюджет screen (`frontend/src/features/pm_budget/`).

**Do:**
1. **Lists** per record type (contracts and awards, variations, acts, invoices, payments) across projects and inside a project, filterable by contragent and activity.
2. **Forms:**
   - commitments with their certification mode (`acts` or `invoices`) and allocations;
   - variations, acts, invoices;
   - payments entered as **gross** amounts, with the acts or invoices they settle or an explicit VAT treatment. The form shows the derived net and VAT before saving. A payment with neither stays a draft and is listed for review (budget rules 6.1);
   - contragents are picked by ЕИК through `pm_contragent_eik` (T04a).
3. **Opening position** per running contract: certified, paid and optionally retention held, as of a date, with an optional supporting document. It creates an opening act or an opening invoice according to the contract's certification mode, plus an opening payment (budget rules 6.2).
4. **Cash flow** on Бюджет: monthly actual and planned per project, plus a portfolio view over the projects the user may see with financials.
5. **Permissions:** everything here requires financials (`can_see_financials`, T03a).

**Acceptance:**
- A record entered on Договори и плащания appears in the Бюджет drawer behind the figure it changes.
- Cases 17, 21, 22, 23 and 24 pass when entered through the forms.
- An invoice on an `acts` contract that is linked to no act shows a review flag and does not change certified.
- Cash flow per month matches the budget rules for the T02 projects, and the portfolio view leaves out projects without financials.
- A user without financials gets 403.
