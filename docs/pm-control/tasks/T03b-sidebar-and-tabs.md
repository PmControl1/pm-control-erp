# T03b · The 13-item sidebar and tabbed pages

**Phase A** · depends on: T03a · also read: nothing beyond [CORE.md](../CORE.md) · branch `pm/T03b-sidebar-tabs`

**Goal:** staff see 13 sidebar items, one screen per job. Each is the best existing screen for its job, or a new one. Every duplicate stays installed but hidden.

| Sidebar item | What it is | Built from |
| --- | --- | --- |
| **Търсене** (Search) | One box. A number, name or code lists documents open at the right page; a question gets an answer with sources | New (T14a, T20) |
| **Обекти** (Projects) | The project list. A project opens the items below filtered to it, plus the **Извличане** (extraction) action on any file | Existing projects |
| **Документи** | All documents with revisions, approvals, project, activity and contragent | Existing Documents screen `/files`, extended in T09 |
| **Бюджет** | The budget screen, cash flow, rate reuse and comparison | New (T06a, T06b, T07) |
| **Договори и плащания** | Contracts, variations, acts, invoices and payments | New (T06b) |
| **Контрагенти** | Counterparties with ЕИК, their contracts and documents | Existing Contacts `/contacts` |
| **Чертежи и модели** | Tabs: BIM viewer, DWG, PDF measurements, drawing sheets | Existing `/bim`, `/dwg-takeoff`, `/takeoff`, `/sheets` |
| **КСС** | Bills of quantities | Existing `/boq` |
| **Надзор** (Supervision) | Tabs: all open items, inspections, punch list, NCR, supervision visits | Existing `/issues`, `/inspections`, `/punchlist`, `/ncr`, `/site-supervision` |
| **График** (Schedule) | Tabs: schedule, tasks, deadlines | Existing `/schedule`, `/tasks`, `/deadlines` |
| **Снимки и дневник** | Tabs: photos, site diary | Existing `/photos`, `/daily-diary` |
| **Срещи** (Meetings) | Meetings and minutes | Existing `/meetings` |
| **За проверка** (To check) | Only what the system could not file or check with confidence | New (T19) |

Duplicates that stay hidden include CDE, transmittals, submittals and the inbox (documents); OCE's contracts, payment clock, variations and change orders (Договори и плащания); cost control, 5D, EVM and CVR (Бюджет); field diary and field reports (Снимки и дневник); advanced schedule and takt (График); coordination, clash, BCF and model review (Чертежи и модели); and the AI estimators, agents, advisor and chat (replaced by Ask).

**Where:**
- `frontend/src/app/layout/workspaces.ts` and `workspaces.test.ts`, `navCatalog.ts` (154 screens in 30 groups), `Sidebar.tsx`, `App.tsx`;
- the deployment setting from T03a;
- the existing pages: `features/documents` (`FileManagerPage`, `PhotoGalleryPage`), `ContactsPage`, `BIMPage`, `DwgTakeoffPage`, `TakeoffPage`, `SheetsIndexPage`, `BOQListPage`, `features/issues/IssuesHubPage.tsx` and `useAllIssues.ts`, `InspectionsPage`, `PunchListPage`, `NCRPage`, `SiteSupervisionPage`, `SchedulePage`, `TasksPage`, `DeadlinesPage`, `DailyDiaryPage`, `MeetingsPage`.

**Do:**
1. Add a workspace with the 13 items above, in that order, shown whenever the deployment setting says `pm_supervision`. Use short Bulgarian labels and English fallbacks through `scripts/i18n.py`.
2. **Tabbed items.** Чертежи и модели, Надзор, График and Снимки и дневник are each one page with tabs that render the existing pages. Do not copy or rewrite those pages. The URL keeps the tab, for example `/supervision?tab=ncr`.
3. **Надзор's first tab** is the Issues hub (`/issues`). `useAllIssues.ts` queries six sources: markups, punch list, NCR, clash, BCF and site-logistics neighbour issues. Query only the sources whose modules are enabled, so hidden ones raise no 403 banners, and never deep-link to a hidden screen. If the inspections and supervision-visit APIs expose an open or closed status, add them as sources; otherwise leave them on their own tabs. Say in the PR which sources the tab includes.
4. **Project view.** Inside a project, the same items appear as tabs filtered to that project.
5. **New screens.** Търсене, Бюджет, Договори и плащания and За проверка get placeholder pages now. T06a, T06b, T14a, T19 and T20 fill them.
6. **"Още модули"** (more modules) is shown only to `ADMIN`. An admin can switch a hidden screen on for the firm through the T03a endpoint, which adds it to the sidebar. Nothing is deleted.
7. **403 handling.** A page whose API returns 403 (for example КСС without financials) shows a short message saying the user has no access, not an error banner.
8. Leave the About page and any licence or source links exactly where and as they are (R13).

**Acceptance:**
- A staff user's sidebar shows exactly the 13 items, in order. Each tabbed item shows its tabs, and each tab renders the existing page.
- The Надзор "all open items" tab shows no rows from hidden modules and no error banners.
- An admin switching a hidden screen on makes it appear for staff.
- Without financials, the КСС screen shows the no-access message.
- Switching the deployment to another profile restores the old navigation.
- The existing navigation tests and harness checks pass unchanged.
