# T06a · Бюджет screen, versions and export

**Phase B** · depends on: T04b, T05 · also read: [budget-rules.md](../budget-rules.md) · branch `pm/T06a-budget-screen`

**Goal:** the director's budget screen. In this phase commercial records come from T06b's forms or the API, which matches today's Excel effort. Phase D automates the entry.

**Where:** the `pm_cost` router; `frontend/src/features/pm_budget/` → **Бюджет**, filling its T03b placeholder.

**Do:**
1. **The screen:** a tree of activities with expandable lines. Columns:
   - basis and quantity, rate per unit;
   - budget, per m² РЗП;
   - committed, certified, invoiced, paid, unpaid (with retention), advance;
   - remaining work, forecast, forecast per unit and per m² РЗП;
   - saving or overrun, procurement saving;
   - latest note.

   Also show the unallocated row, the contingency line, project totals in EUR, and the areas panel (edit the project's areas there).
2. **The drawer:** every number opens the records and documents behind it.
3. **Versions:**
   - create and edit draft versions and their lines and contingency;
   - approve a version (project role `MANAGER` or above, with financials). Approval stores the line quantities and the РЗП area (budget rules 6.3);
   - "Recalculate from current areas" on an approved version creates a new draft;
   - versions side by side: preliminary, original, working design and current, with differences.
4. **Estimates and notes:** forms for typed estimates and per-activity notes, on this screen.
5. **Export to .xlsx:** the screen as shown, with codes, lines, the columns above and notes.
6. **Permissions:** everything here requires financials (`can_see_financials`, T03a).

**Acceptance:**
- The screen reproduces the 6.4 expected values, with records created through the API from the T02 fixtures.
- Changing an area updates the affected lines of draft versions without a reload of other data, and leaves approved versions unchanged (cases 13 and 25).
- The export's numbers equal the screen's.
- A user without financials gets 403.
