# T03a · Deployment workspace, API gate and financials permission

**Phase A** · depends on: T01, T02 · also read: nothing beyond [CORE.md](../CORE.md) · branch `pm/T03a-workspace-permissions`

**Goal:** the deployment runs the `pm_supervision` profile for everyone. Every screen outside it is blocked for staff in the backend (R7, R12). Financial content is visible only with the financials permission. The sidebar itself is T03b.

**Where:**
- `backend/app/core/onboarding_presets.py` (presets with `key=`; `_CORE_MODULES` at line 32) and `backend/app/core/permissions.py` (roles and the permission registry);
- `frontend/src/app/layout/workspaces.ts` and `useCompanyWorkspace.ts`: today the profile is stored **per user**, in `metadata.onboarding.company_type`;
- `backend/app/modules/ai/workspace.py`: the pattern for a deployment-wide setting (one row, set by the owner, cached per worker);
- `backend/app/modules/projects/access.py` (`project_access`, `membership_exists`) and `member_service.py`;
- `backend/app/modules/boq/router.py` (about 50 endpoints, including Excel and PDF exports).

**Do:**
1. **Deployment workspace setting.** Add one deployment-wide setting, following `ai/workspace.py`: the active profile and the list of extra screens an admin has switched on. When it says `pm_supervision`, it overrides each user's own profile choice. The outer gate (step 3) and the sidebar (T03b) read this one setting. With no setting stored, everything behaves as today.
2. **Preset `pm_supervision`** ("Client-side project management and supervision"). It enables these modules and nothing else:
   - `projects`, `documents`, `file_versions`, `file_approvals`, `contacts`;
   - `bim_hub`, `dwg_takeoff`, `takeoff`, `cad`, `boq`;
   - `inspections`, `punchlist`, `ncr`, `site_supervision`;
   - `schedule`, `tasks`, `deadlines`, `daily_diary`, `meetings`;
   - `file_search`, `search`, `erp_chat`, `ai`, `connectors`, `einvoice`;
   - `pm_cost`, which this task creates with only its permission table (step 4).

   `pm_archive` and `pm_intake` are added by the tasks that create them (T08, T11), to the preset and to the allowlist in step 3.

   `_CORE_MODULES` forces modules such as `costs`, `catalog`, `assemblies`, `dashboards` and `architecture_map` on in every preset, and a test keeps `onboarding_presets.py` in sync with `frontend/src/features/onboarding/modules.ts`. **Do not change `_CORE_MODULES`.** The gate in step 3 blocks those screens for staff instead.
3. **Outer gate** for a deployment on `pm_supervision`:
   - Non-admin users may call only an allowlist of API prefixes: the preset's modules, the screens an admin switched on, and the core endpoints the shell needs. Find those core endpoints from the frontend's network calls.
   - Everything else returns 403.
   - This gate is in addition to per-record checks, not instead of them.
   - Add an admin-only endpoint that switches a hidden screen on or off. It updates the setting from step 1; nothing is deleted.
4. **Financials permission** per project member. Create the module `pm_cost` (`make module-new NAME=pm_cost`) with one table, `pm_member_financials` (project, user, granted by, granted at), so the core membership table stays untouched. Without it:
   - budget endpoints return 403;
   - amounts, rates and prices are left out of every API response;
   - documents of a financial type (contract, act, invoice, payment, priced КСС, offer) are not returned at all;
   - **every КСС/BOQ endpoint returns 403**, exports included. Do not try to strip prices across the BOQ routes. If staff without financials later need a quantity-only КСС view, it will be one separate read-only endpoint.

   Provide one helper, `can_see_financials(user, project)`. T06a, T06b, T14a and T20 must use it.

**Acceptance:**
- A staff token calling a hidden duplicate gets 403, for example CDE, OCE contracts, field diary, payroll, or a core screen such as `/costs`. An admin gets the normal response.
- An admin switching a hidden screen on stops the 403 for staff.
- A user's own profile choice does not change what the gate allows while the deployment is on `pm_supervision`.
- With no deployment setting stored, every existing profile behaves as before, and the existing harness checks pass unchanged.
- Without financials, every КСС/BOQ endpoint returns 403, including the Excel and PDF exports.
- `can_see_financials` is false for a member without the grant and true with it. A test-only endpoint guarded by it returns 403 and 200 respectively. Real endpoints are tested in T06a, T06b, T14a and T20.
