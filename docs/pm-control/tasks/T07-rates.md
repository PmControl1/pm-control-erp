# T07 · Rates: reuse, reference projects, comparison

**Phase B** · depends on: T06b · also read: [budget-rules.md](../budget-rules.md) (6.3, case 14) · branch `pm/T07-rates`

**Goal:** the director's habit of building a budget from a finished project's rates, without importing workbooks.

**Where:** `pm_cost`; `frontend/src/features/pm_budget/`.

**Do:**
1. **New budget from rates.** Choose a source: a project's budget version, a project's actual rates (6.3), or a reference project.
   - Lines are copied with their basis kinds, mapped to the new project's areas.
   - Each line stores its rate source and the source rate at copy time.
   - An overridden rate requires a note.
   - When the source rate later differs, the line shows it; "refresh" is manual.
2. **Reference projects.** A form for name, year, building type, areas and one rate or amount per activity.
   - **Paste:** accept tab-separated text with two or three columns (code, amount or rate, optional basis) in Bulgarian number format.
   - Show a preview with unmatched codes highlighted before saving.
   - Do not build a workbook parser.
3. **Comparison for one activity across projects.** Columns: project, year, building type, РЗП, basis, total, per unit, per m² РЗП, and the label final, forecast or reference.
   - Filters: year and building type.
   - "Use this rate" copies it into a draft budget line, with its source.
4. Everything requires financials. Projects without financials permission are excluded from comparisons.

**Acceptance:**
- Case 14 passes.
- Pasting `03.2⇥60,00` and `02.1⇥1 250,50` creates two rates; an unknown code is held for correction, not dropped.
- The comparison lists live and reference projects with correct labels.
- A user without financials on one project does not see it in the comparison.
