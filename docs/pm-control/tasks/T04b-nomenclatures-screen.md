# T04b · Номенклатури: activity catalogue and area kinds

**Phase B** · depends on: T04a · also read: nothing beyond [CORE.md](../CORE.md) · branch `pm/T04b-nomenclatures`

**Goal:** the owner and the director can create and maintain the firm's activity catalogue and area kinds in the app. Without this, the Phase B gate (entering a running project by hand) cannot be done without raw SQL. The real catalogue is entered on the office deployment only (R1).

**Where:** `pm_cost` router; new `frontend/src/features/pm_nomenclatures/`. It is an admin settings page, not a sidebar item (the sidebar stays at 13).

**Do:**
1. **Activity catalogue:** a tree with create, rename, reorder, move under another parent, deactivate, and split.
   - A rename keeps the activity's ID.
   - A split creates the new activities and records `replaced_by` on the old one. Existing records keep pointing at the old activity until someone reallocates them.
   - Nothing is ever hard-deleted once records use it.
2. **Paste:** accept tab-separated text with two or three columns (code, name, optional parent code). Show a preview before saving, with duplicate codes and unknown parent codes highlighted.
3. **Area kinds:** the same create, rename, reorder and deactivate actions for the firm's list of area kinds.
4. **Permissions:** only `ADMIN` may edit. Every signed-in user may read the catalogue, since documents and budgets show its codes.

**Acceptance:**
- A pasted catalogue of 50 synthetic codes with three levels creates the right tree; a duplicate code or an unknown parent is held for correction, not dropped.
- A rename keeps the ID, and existing budget lines show the new name.
- A split records `replaced_by` and leaves existing records untouched.
- A non-admin gets 403 on every write.
