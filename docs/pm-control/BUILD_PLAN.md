# PM Control: build plan for coding agents (v2)

Version 2.1 (navigation: 13 items) · 14 December 2026 · work branch: `lab` · baseline: commit `8d29f02`

This plan turns the agreed product scope into ordered tasks. Work through them in order: every task depends only on tasks before it. Each task says what to build, where in the code, and how to prove it is done. Line numbers refer to commit `8d29f02`; if they have drifted, find the code by the symbol names given.

## What changed from v1

- **Budget maths corrected.** Balances are calculated per commitment and then added up; acts and their invoices are no longer counted twice; advances change cash, not cost (section 6).
- **Cost control comes first.** The budget screen needs no intake, OCR or AI, so it moves ahead of them (Phase B).
- **The director's rate reuse is covered:** several budget lines per code, each with its own basis linked to the project's areas; a new budget from another project's actual rates; reference rates for past projects, typed or pasted; a comparison of one activity across projects.
- **A firm-wide activity catalogue** with permanent IDs, so codes mean the same thing in every project.
- **Three modules instead of one:** `pm_cost`, `pm_archive`, `pm_intake`.
- **New pieces:** a holding area for documents not yet assigned to a project; approvals by purpose; opening positions for running contracts; a "financials" permission; a mailbox source; a Bedrock provider.
- **Intake:** a sorter step and an input step; the app checks and writes, never the AI; the sender gets a receipt with undo.
- **Search:** one box, two engines. Find is a hybrid search; Ask answers from app functions for numbers and from passages (RAG) for "what does it say".
- **Measured targets** on a private set of real documents that never enters the repository.
- **Navigation:** 13 sidebar items, one per job, instead of v1's three. They include the supervision screens the firm uses (Надзор, График, Снимки и дневник, Срещи). Duplicate screens stay hidden.

---

## 0. How to work

1. **One task at a time, in order.** One task = one branch (`pm/T06-budget-screen`) = one pull request. Do not start the next task until the current task's acceptance checks pass.
2. **Work on `lab`.** Branch from `lab` and open every pull request into `lab`. `main` is production: never push to it or open a pull request into it. Only the owner merges, and only the owner promotes `lab` to `main`.
3. **Read `DEVELOPING.md` before the first task.** It explains the module loader, the two frontend systems, locales and migrations.
4. **Backend layer order:** models → schemas → repository → service → router → tests. Scaffold a module with `make module-new NAME=...`; `backend/app/modules/boq/` is the worked example.
5. **Frontend:** pages under `frontend/src/features/<name>/` need an explicit import and route in `frontend/src/app/App.tsx`. Navigation goes through the workspace in `frontend/src/app/layout/workspaces.ts` (T03).
6. **Strings:** every new UI string in Bulgarian and English. Use `scripts/i18n.py add KEY --en "..."` then `scripts/i18n.py set KEY --lang bg "..."`. Never hand-edit the locale bundles.
7. **Migrations:** `make migrate-new MSG="..."`. Check `make migrate` and `make migrate-down` on a clean and on an upgraded database.
8. **Before opening a PR:** `make lint`, `make typecheck`, `make test-backend`, `make test-frontend`, plus the task's acceptance tests, each with positive and negative controls.
9. **If an acceptance check cannot be met,** stop and report what blocks it. Never weaken or delete a test to get green.
10. **Keep the PR small.** If a task grows past what one reviewer can check in an hour, split it and say so in the PR.
11. **Module boundaries (section 4) are enforced in review.** `pm_cost` must not import `pm_archive` or `pm_intake`.

---

## 1. What we are building

PM Project Management supervises construction projects for investors. The director tested the full ERP and found it too complex. What he needs:

- one central place where documents land, tracked by **project**, **activity code** and **contragent**;
- search and questions over those documents, with the source page shown;
- extraction from PDF, DWG/DXF and IFC;
- **an equivalent of his budget workbook**: budgets per activity code with their own measurement bases, price per unit and per m² of РЗП, preliminary and working-design versions, committed, certified, paid, unpaid, remaining work, forecast, overrun and saving, contingency, monthly cash flow, tender comparison, notes, Excel export;
- **reuse of actual rates**: start a new budget from a finished project's rates per code and adjust them, and compare one activity's cost across projects.

**Principle: automate the workflows the firm already has. Add no new steps and no new complexity for staff.**

**Navigation: one screen per job.** OCE has 154 screens in 30 sidebar groups, and many do the same job. Staff see 13 items. Each is the best existing screen for its job, or a new one; every duplicate stays installed but hidden (T03).

| Sidebar item | What it is | Built from |
| --- | --- | --- |
| **Търсене** (Search) | One box. A number, name or code lists documents open at the right page; a question gets an answer with sources | New (T14, T20) |
| **Обекти** (Projects) | The project list. A project opens the items below filtered to it, plus the **Извличане** (extraction) action on any file | Existing projects |
| **Документи** | All documents with revisions, approvals, project, activity and contragent | Existing Documents screen `/files`, extended in T09 |
| **Бюджет** | The budget screen, cash flow, rate reuse and comparison | New (T06, T07) |
| **Договори и плащания** | Contracts, variations, acts, invoices and payments | New (T06) |
| **Контрагенти** | Counterparties with ЕИК, their contracts and documents | Existing Contacts `/contacts` |
| **Чертежи и модели** | Tabs: BIM viewer, DWG, PDF measurements, drawing sheets | Existing `/bim`, `/dwg-takeoff`, `/takeoff`, `/sheets` |
| **КСС** | Bills of quantities | Existing `/boq` |
| **Надзор** (Supervision) | Tabs: all open items, inspections, punch list, NCR, supervision visits | Existing `/issues`, `/inspections`, `/punchlist`, `/ncr`, `/site-supervision` |
| **График** (Schedule) | Tabs: schedule, tasks, deadlines | Existing `/schedule`, `/tasks`, `/deadlines` |
| **Снимки и дневник** | Tabs: photos, site diary | Existing `/photos`, `/daily-diary` |
| **Срещи** (Meetings) | Meetings and minutes | Existing `/meetings` |
| **За проверка** (To check) | Only what the system could not file or check with confidence | New (T19) |

Duplicates that stay hidden include CDE, transmittals, submittals and the inbox (documents); OCE's contracts, payment clock, variations and change orders (Договори и плащания); cost control, 5D, EVM and CVR (Бюджет); field diary and field reports (Снимки и дневник); advanced schedule and takt (График); coordination, clash, BCF and model review (Чертежи и модели); and the AI estimators, agents, advisor and chat (replaced by Ask).

### Not in scope

- Importing or parsing the director's old workbooks. Past projects' rates are typed or pasted into reference tables (T07).
- AI-generated budgets and similarity search across projects. They come later, once several finished projects are in the system.
- Location, digital-twin or progress-monitoring dimensions.
- Removing OCE modules. Everything else stays installed and hidden (T03).
- Sidebar items beyond the 13 above, or showing an OCE screen that duplicates one of them.
- Microservices, a separate graph database, a multi-agent framework, model-written SQL.
- Automatic edits to a priced КСС or BOQ; accounting postings for supervised projects.

---

## 2. Hard rules for every task

| # | Rule |
| --- | --- |
| R1 | **No real project data in the repository.** Fixtures are synthetic and generated in code (T02). Do not copy codes, names, layouts, rates or amounts from any real workbook, invoice or drawing, and do not model "synthetic" files on a real project. The firm's activity catalogue, reference rates and the private evaluation set (section 8) exist only on the office deployment. |
| R2 | **Zero postings for supervision.** Nothing in `pm_*` may call `finance` posting (`invoice_capture_service.py`, method `post`, lines 435–508, creates a journal entry and a payable). |
| R3 | **No silent bill edits.** A suggestion, link or comparison never writes quantity, rate or total on a priced КСС/BOQ line. Only an explicit acceptance by an authorised estimator can (T21). |
| R4 | **Immutable revisions.** Every result points to the fixed bytes (content hash) of a specific revision. A revision is never overwritten (T08). |
| R5 | **Evidence for every extracted value:** raw printed text, page, position, method (rule, OCR, model, manual), and who confirmed it. A value that cannot be found in its source is not accepted. |
| R6 | **The application computes every total and writes every record.** A model returns a filled form or chooses which app function to call. It never adds up numbers, never writes SQL and never writes to the database. |
| R7 | **Permissions are checked in the backend** on every request, including search snippets, counts, previews, exports, chat history and AI tool inputs. Hiding a menu item is not access control. |
| R8 | **Approved and latest revisions are different things.** Answers use the revision approved for the purpose (construction by default) and mention a newer draft. |
| R9 | **One AI provider: Claude on Amazon Bedrock (EU), configured once by the owner** (T17). The model is configurable per job and starts as one model for all jobs. A provider or model failure stops the step; it never falls back to another provider or model. |
| R10 | **Tests never call a real model or a real external service.** Mock them. Real-model evaluation runs only through `scripts/pm/eval_*.py`, by hand, with `PM_EVAL_REAL_MODEL=1`. |
| R11 | **Bulgarian first.** Bulgarian UI, Bulgarian document parsing (labels, number and date formats), Cyrillic OCR. English stays available. |
| R12 | **Hide, don't delete.** Do not remove modules, routes or tables to simplify. |
| R13 | **Do not touch licence, About or attribution pages** unless the owner asks. |
| R14 | **Balances are computed per commitment, then added up** (section 6). Never compute unpaid, advance or remaining work from totals that net different contractors against each other. |

---

## 3. Glossary

| Term | Meaning |
| --- | --- |
| РЗП | Gross built-up area (разгъната застроена площ). Each project chooses which area entry is its РЗП denominator, by default "РЗП with basement" |
| КСС | Bill of quantities with prices (количествено-стойностна сметка) |
| Акт 19 / протокол обр. 19 | Protocol certifying completed works, usually cumulative |
| СМР | Construction and installation works |
| Контрагент | Counterparty: contractor, supplier, designer, investor |
| ЕИК | Bulgarian company identification number; validated by `backend/app/core/party_identifiers/bg.py` |
| Activity | A node in the firm-wide activity catalogue, with a permanent ID and a code such as a four-digit hierarchy |
| Basis | What a budget line is measured in: one or more of the project's area entries (summed), or a typed quantity with a unit |
| Commitment | A contract, an award not yet contracted, or a direct cost (payments with no contract) |
| Opening position | A running contract's value, certified and paid amounts as of a date, typed once when a project starts in PM Control |
| Reference project | A past project kept only as areas and rates per activity, for comparisons and new budgets |
| Intake item | A received file waiting to be filed; it may not have a project yet |
| Sorter step / input step | The two AI steps of intake: decide where a document goes; fill its form |

---

## 4. Architecture

One application, one PostgreSQL database, one worker process. Three new backend modules:

| Module | Owns | May import |
| --- | --- | --- |
| `pm_cost` | Activity catalogue, project areas, budgets and lines, commitments, variations, acts, invoices, payments, settlements, estimates, notes, reference projects and rates, the calculation engine, the budget screen API | existing `projects`, `contacts`, `documents` (by ID only), `core` |
| `pm_archive` | PM revision metadata (reusing `file_versions` where it fits), approvals (reusing `file_approvals` where it fits), document links, extraction runs, field evidence, the page and chunk index, Find | `pm_cost` (activity IDs), existing `documents`, `file_versions`, `file_approvals`, `file_search`, `bim_hub`, `dwg_takeoff`, `cad` |
| `pm_intake` | Sources (folder, upload, Dropbox, mailbox), intake items and batches, the pipeline, review items, receipts | `pm_cost`, `pm_archive`, existing `connectors`, `einvoice`, `ai` |

Ask extends the existing `erp_chat` module with fixed functions that call `pm_cost` and `pm_archive` services.

- **Frontend:** workspace profile `pm_supervision`; new pages under `frontend/src/features/pm_*/`.
- **AI (R9):** Claude Sonnet 5.5 on Amazon Bedrock through an EU cross-region inference profile, for every job at first. Haiku 5.5 for sorting or Opus 5.5 for hard cases are added per job only if the evaluation shows a gain. Confirm the profile IDs in the Bedrock console.
- **Search:** PostgreSQL full-text search (`simple` configuration), `pg_trgm` for identifiers, and `pgvector` for meaning-based matching, all in one database so permission filters run in the same query. Embeddings: multilingual-e5-large-instruct, computed by the worker on CPU.
- **OCR:** PDF text layer first, then Tesseract `bul+eng` page by page.
- **Storage:** keep `STORAGE_BACKEND` (`backend/app/core/storage.py`). Every processed revision's bytes are stored under a content-addressed key.

---

## 5. Phases and gates

| Phase | Tasks | Gate before the next phase |
| --- | --- | --- |
| A. Foundation | T01–T03 | Staging is isolated; a staff user sees exactly the 13 sidebar items of section 1; hidden modules return 403; the financials permission hides amounts |
| B. Cost control, no AI | T04–T07 | Every case in section 6.4 passes. On staging, the owner and the director enter one running project by hand (outside the repo); the budget screen's totals match his workbook for the same date, or every difference is explained in writing. A new synthetic budget is created from another project's rates |
| C. Archive and intake mechanics, no AI | T08–T16 | Every edge case in T08–T16 passes; Find meets its targets (section 8); no result exposes a document the user cannot open |
| D. AI filing and Ask | T17–T20 | Section 8 targets met on the private set of real documents |
| E. Quantities | T21–T22 | All T21 controls pass; no test changes a priced bill or creates a posting |

Before Phase A, the owner runs a five-day experiment with staff using the current viewers. Agents do not run it.

**Stop and report immediately** if any change could disclose a document to an unauthorised user, lose an approved source, show a wrong revision as authoritative, present an incomplete quantity as complete, net balances across contractors, or change a priced bill or ledger.

---

## 6. Budget calculation rules

These rules are normative. T05 implements them; T06, T07, T18 and T20 use them.

### 6.1 Conventions

- All amounts are net of VAT. VAT is stored on invoices and payments and shown separately.
- Amounts are `Decimal`. Round half-up to 2 decimals only for display and export.
- Each project has a currency (EUR by default). BGN records convert at the fixed rate 1.95583 through `backend/app/core/euro_conversion.py` (lines 89–150).
- Only records with status `confirmed` count. `draft` and `void` records are ignored.

### 6.2 Per commitment

A commitment `k` is a contract, an award not yet replaced by a contract, or a direct cost. Payments with no contract are grouped into one direct commitment per (contragent, activity). An award replaced by a contract (`supersedes`) is ignored.

| Quantity | Rule |
| --- | --- |
| Value `V` | Contract (or award) value + approved variations |
| Pending `Vp` | Pending variations marked "include in forecast" |
| Certified `C` | If the commitment has acts: the latest confirmed cumulative act value. If it has none: the sum of its invoices, credit notes negative. An invoice linked to an act never adds. An invoice on a commitment with acts but linked to none is flagged for review and does not count. For a direct commitment: `C = P` |
| Invoiced `I` | Sum of invoices (information only) |
| Paid `P` | Sum of payments, including advances |
| Retention `Rt` | Retention held on the latest act, if recorded (information; part of unpaid) |
| Unpaid | `max(C − P, 0)` |
| Advance outstanding | `max(P − C, 0)` |
| Forecast `F` | `max(V + Vp, C)` for contracts and awards; `C` for a direct commitment |
| Remaining work | `F − C` |
| Cash still to pay | `max(F − P, 0)`. If `P > F`, flag "overpaid" |

### 6.3 Per activity and per project

- A commitment's amounts are split across activities by its allocations (amounts or percentages that sum to its value). Acts, invoices and payments follow the commitment's allocation unless they carry their own.
- Activity totals are sums over commitments:
  - **Committed** = sum of `V` over contracts and awards.
  - **Certified, invoiced, paid, unpaid, advance and retention** are the sums of the per-commitment values.
- Then, per activity:
  - **Budget** `B` = sum of the approved budget version's lines for the activity.
  - **Forecast at completion** = sum of commitment forecasts + typed estimates for work not yet contracted.
  - **Remaining work** = forecast − certified.
  - **Cash still to pay** = sum of the commitments' cash still to pay + the estimates.
  - **Variance** = `B − forecast`. Show it as **saving** (positive) or **overrun** (negative).
  - **Procurement saving** = budget − award or contract value, per activity with a commitment.
- **Parents** in the activity tree are sums of their children for every quantity, including variance. The parent shows the net variance; its drawer lists the overruns of its children.
- A payment with neither a commitment nor an activity appears in an **Неразпределени** (unallocated) row. It counts in the project's total paid, not in any activity.

**Budget lines:**

- An activity may have several lines, each with its own basis.
- Line amount = rate × basis quantity, unless an amount is typed.
- A basis made of area entries recalculates when those areas change.
- Rate per unit is shown per line. It is shown per activity only when all its lines share one basis.
- Per m² РЗП = amount ÷ the project's РЗП area.
- Contingency is its own line: a percentage of the sum of the other lines.

**Actual rates** of a project, for reuse and comparison:

- Per activity: forecast at completion ÷ basis quantity, and per m² РЗП.
- Per line: only when every allocation of that activity names a budget line.
- The rate is labelled **final** when the project is marked complete, and **forecast** otherwise.

**Cash flow per month:**

- Actual = payments in that month.
- Planned = unpaid acts in their due month (act date + payment term, default 30 days), plus the rest of the cash still to pay, spread evenly to the project's end date or over months the user sets.
- The portfolio view sums the projects the user may see with financials.

### 6.4 Acceptance cases (synthetic numbers; amounts in EUR)

| # | Setup | Expected |
| --- | --- | --- |
| 1 | Activity A1 budget 100,000. Contract K1 80,000 on A1. Acts cumulative 30,000 then 50,000; invoices 30,000 (act 1) and 20,000 (act 2); payment 40,000. Estimate 5,000 for uncontracted A1 work | Certified 50,000 (not 100,000), invoiced 50,000, paid 40,000, unpaid 10,000, forecast 85,000, remaining 35,000, saving 15,000, cash still to pay 45,000 |
| 2 | Activity A2 budget 120,000. Contract K2 100,000; advance paid 20,000; no acts | Certified 0, advance 20,000, unpaid 0, forecast 100,000 (not 120,000), saving 20,000, cash still to pay 80,000 |
| 3 | Case 2, then an act cumulative 30,000 with advance recovery 6,000, paid 24,000 | Certified 30,000, paid 44,000, advance 14,000, unpaid 0, forecast 100,000 |
| 4 | Activity A3: contractor X certified 50,000, paid 40,000; contractor Y certified 40,000, paid 50,000 | Unpaid 10,000 and advance 10,000 (not 0 and 0) |
| 5 | Award 90,000 on A4, then contract 85,000 that supersedes it | Committed 85,000 (not 175,000) |
| 6 | Contract 10,000 on A5, no acts; invoice 10,000, credit note −2,000 | Certified 8,000, forecast 10,000, remaining 2,000 |
| 7 | Contract 50,000; approved variation 6,000; pending variation 4,000 | Forecast 56,000; with the pending variation marked "include", 60,000 |
| 8 | Contract 20,000; cumulative act 23,000 | Forecast 23,000, remaining 0 |
| 9 | Direct payment 3,000 to a contragent on A6, no contract | Certified 3,000, paid 3,000, forecast 3,000 |
| 10 | Payment 4,000 with no commitment and no activity | In the unallocated row; in project paid; in no activity |
| 11 | Parent with children: variance +15,000 and −5,000 | Parent variance +10,000; drawer lists the 5,000 overrun |
| 12 | Areas: offices 9,000 m², garage 2,000 m², РЗП 12,500 m². Activity with two lines: offices at 60/m², garage at 40/m² | 540,000 + 80,000 = 620,000; per m² РЗП 49.60; no single per-unit rate shown for the activity |
| 13 | Case 12, garage area changed to 2,200 m² (the РЗП entry stays 12,500) | Garage line 88,000; total 628,000; per m² РЗП 50.24 |
| 14 | New project (offices 6,000, garage 1,500, РЗП 8,000) budgeted from case 12's rates; offices rate overridden to 65 with a note | 390,000 + 60,000 = 450,000; note kept; source rate 60 shown beside 65 |
| 15 | Contingency 7% on lines totalling 620,000 | Contingency line 43,400; budget 663,400 |
| 16 | Payment 19,558.30 BGN | 10,000.00 EUR |
| 17 | Contract 200,000 with opening position certified 120,000, paid 100,000; later act cumulative 150,000 | Unpaid 20,000; after the act, certified 150,000 (not 270,000), unpaid 50,000 |
| 18 | Act cumulative 50,000 with retention 2,500; payments 47,500 | Unpaid 2,500, shown as "of which retention 2,500" |
| 19 | Any case | Zero `finance` journal entries created (R2) |

---

## 7. Tasks

### Phase A · Foundation

#### T01 · Safe staging

**Goal:** a staging stack that cannot affect the office deployment.

**Where:** `deploy/pmpm/docker-compose.yml` (lines 25–129: moving image tag, `postgres:16-alpine` at line 27, host ports 80 and 443), `deploy/docker/Dockerfile.unified` (HTTP health check, lines 339–342).

**Do:**
1. Add `deploy/pmpm/docker-compose.staging.yml` as an override with:
   - a pinned image digest;
   - no Caddy service;
   - the app bound to a free loopback port;
   - separate database and file volumes, and its own credentials;
   - Postgres image `pgvector/pgvector:pg16`.
2. Disable outbound mail, connector sync and model calls in staging through environment settings. Document the variable names in `deploy/pmpm/STAGING.md`.
3. Add `scripts/pm/staging_baseline.sh`. It prints the image digest, data volumes, CAD/BIM converters, Tesseract languages, available Postgres extensions, startup time, memory use and active jobs.
4. Add a backup and restore script that handles the database and file volumes together.
5. **A `lab` image.** Today images are published only from `main` (`.github/workflows/pmpm-ci.yml`). Also publish images from `lab`, tagged `lab` and `sha-<commit>`. Staging runs the `lab` image; the office deployment keeps running `main`.
6. In `STAGING.md`, write down the production switch to the pgvector image. The owner applies it to production before T14 is deployed.

**Acceptance:**
- The merged compose config publishes no port 80 or 443 and binds only to loopback.
- Staging starts on a clean database and on a copy of an upgraded one.
- `CREATE EXTENSION vector` works on staging.
- Backup → restore gives the same document count and file hashes.

#### T02 · Synthetic fixture generator

**Goal:** one deterministic generator that every later test uses, with no real data (R1).

**Where:** new `backend/tests/fixtures/pm_synthetic/` and `scripts/pm/make_synthetic_set.py`.

**Do:** generate from a seed:
1. An invented activity catalogue (for example `01 Проектиране`, `02 Конструкция`, `02.1 Подземна част`, `03.2 ОВК`).
2. Three projects with area entries (РЗП, garage, ground floor, offices, roof, landscaping) and invented contragents with valid-checksum ЕИК numbers.
3. Two reference projects, with areas and rates only.
4. Budgets in two versions with several lines per activity and area-linked bases.
5. Every case in section 6.4, with its expected results.
6. Documents rendered as files:
   - digital PDFs in Bulgarian;
   - a PDF whose page 2 is a scanned image containing `FACADE-731` and `17 март 2027 г.`;
   - one scanned bundle containing an Акт 19, its invoice and a payment order;
   - a bilingual invoice with space thousands separators (`12 300,00`);
   - a КСС `.xlsx`, an XML e-invoice, a PDF with a ruled table;
   - an `.eml` with three attachments.
7. Reuse `backend/app/core/bulgarian_demo_drawings.py` for DXF/IFC cases.
8. An intake file tree: 2,001 small files; two different 9 MiB files of identical size; one file replaced at the same path.
9. Question sets with expected answers, for:
   - Find: at least 60 queries with document and page;
   - Ask content: at least 60 questions with answer and page;
   - Ask unsupported: at least 20 questions whose answer is not in the documents;
   - Ask numeric: at least 20 questions whose answer comes from section 6.
10. Expected results for everything as JSON, written next to the generated files.

**Acceptance:**
- Generating twice with the same seed gives byte-identical files.
- A test asserts that no generated string matches a denylist file kept outside the repo (path from an environment variable; skipped in CI when unset).

#### T03 · PM workspace and permissions

**Goal:** staff see the 13 sidebar items of section 1, one screen per job. Every other screen stays installed but is hidden and blocked for them (R7, R12). Financial content is visible only with the financials permission.

**Where:**
- `backend/app/core/onboarding_presets.py` (presets with `key=`) and `backend/app/core/permissions.py` (roles and the permission registry);
- `backend/app/modules/projects/access.py` (`project_access`, `membership_exists`) and `member_service.py`;
- `frontend/src/app/layout/workspaces.ts` and `workspaces.test.ts`, `navCatalog.ts` (154 screens in 30 groups), `App.tsx`;
- the existing pages: `features/documents` (`FileManagerPage`, `PhotoGalleryPage`), `ContactsPage`, `BIMPage`, `DwgTakeoffPage`, `TakeoffPage`, `SheetsIndexPage`, `BOQListPage`, `features/issues/IssuesHubPage.tsx`, `InspectionsPage`, `PunchListPage`, `NCRPage`, `SiteSupervisionPage`, `SchedulePage`, `TasksPage`, `DeadlinesPage`, `DailyDiaryPage`, `MeetingsPage`.

**Do:**
1. Add the preset `pm_supervision` ("Client-side project management and supervision"). It enables these modules and nothing else:
   - `projects`, `documents`, `file_versions`, `file_approvals`, `contacts`;
   - `bim_hub`, `dwg_takeoff`, `takeoff`, `cad`, `boq`;
   - `inspections`, `punchlist`, `ncr`, `site_supervision`;
   - `schedule`, `tasks`, `deadlines`, `daily_diary`, `meetings`;
   - `file_search`, `search`, `erp_chat`, `ai`, `connectors`, `einvoice`;
   - `pm_cost`, which this task creates with only its permission table (step 4).

   `pm_archive` and `pm_intake` are added by the tasks that create them (T08, T11), to the preset and to the allowlist in step 3.
2. Add a workspace with the 13 items of section 1, in that order. Use short Bulgarian labels and English fallbacks through `scripts/i18n.py`.
   - **Tabbed items.** Чертежи и модели, Надзор, График and Снимки и дневник are each one page with tabs that render the existing pages. Do not copy or rewrite those pages. The URL keeps the tab, for example `/supervision?tab=ncr`.
   - **Надзор's first tab** is the Issues hub (`/issues`). It currently unions five modules, some of them hidden (clash, coordination). Show only rows from modules enabled for the firm, and never deep-link to a hidden screen.
   - **Project view.** Inside a project, the same items appear as tabs filtered to that project.
   - **New screens.** Търсене, Бюджет, Договори и плащания and За проверка get placeholder pages now. T06, T14, T19 and T20 fill them.
   - **"Още модули"** (more modules) is shown only to `ADMIN`. An admin can switch a hidden screen on for the firm, which adds it to the sidebar and to the allowlist. Nothing is deleted.
3. Add an outer gate for firms on `pm_supervision`:
   - Non-admin users may call only an allowlist of API prefixes. Find the core endpoints the shell needs from the frontend's network calls.
   - Everything else returns 403.
   - This gate is in addition to per-record checks, not instead of them.
4. Add a **financials** permission per project member. Create the module `pm_cost` (`make module-new NAME=pm_cost`) with one table, `pm_member_financials` (project, user, granted by, granted at), so the core membership table stays untouched. Without it:
   - budget endpoints return 403;
   - amounts, rates and prices are left out of every API response;
   - documents of a financial type (contract, act, invoice, payment, priced КСС, offer) are not returned at all;
   - the КСС screen shows quantities without rates and totals if the BOQ API can leave them out cleanly. Otherwise it returns 403.

   Provide one helper, `can_see_financials(user, project)`. T06, T14 and T20 must use it.

**Acceptance:**
- A staff user's sidebar shows exactly the 13 items, in order. Each tabbed item shows its tabs, and each tab renders the existing page.
- The Надзор "all open items" tab shows no rows from hidden modules.
- A staff token calling a hidden duplicate gets 403, for example CDE, OCE contracts, field diary or payroll. An admin gets the normal response.
- An admin switching a hidden screen on makes it appear for staff and stops the 403.
- Without financials, the КСС screen shows no rates or totals (or returns 403).
- `can_see_financials` is false for a member without the grant and true with it. A test-only endpoint guarded by it returns 403 and 200 respectively. Real endpoints are tested in T06, T14 and T20.
- Switching the firm to another profile restores the old navigation.

### Phase B · Cost control, no AI

#### T04 · `pm_cost` data model

**Goal:** the tables for activities, areas, budgets and commercial records.

**Where:** `backend/app/modules/pm_cost/` (created in T03). Read first:
- `costmodel/models.py`. `CostCodeList`, at line 516, is per project and stores entries as JSON, so it cannot give permanent IDs.
- `contracts/models.py` (`Contract`, `ContractLine`, `ProgressClaim`) and `contacts`.

**Do:**
1. Create these tables:

   | Table | Key fields |
   | --- | --- |
   | `pm_activity` | permanent ID, code, name, parent, active, replaced_by. A rename keeps the ID; a split creates new activities and records `replaced_by` |
   | `pm_area_kind` | firm list of area kinds (РЗП with basement, garage, ground floor, offices, roof, landscaping, rentable, other) |
   | `pm_project_area` | project, area kind, label, m² |
   | `pm_project_settings` | project, currency, РЗП area kind, building type tag, start and end dates, complete flag |
   | `pm_budget_version` | project, name, kind (preliminary, original, working design, current), status (draft, approved), approved by and at, created from (project version or reference project) |
   | `pm_budget_line` | version, activity, label, basis (area kinds summed, or quantity + unit), rate, typed amount, rate source and source rate at copy time, note. Several lines per activity allowed |
   | `pm_contingency` | version, percentage |
   | `pm_commitment` | project, kind (contract, award, direct), number, date, contragent, PM role (party, observer), value, currency, supersedes, status, document |
   | `pm_allocation` | commitment, act, invoice or payment; activity; optional budget line; amount or percentage |
   | `pm_variation` | commitment, number, amount, status (approved, pending, rejected), include in forecast |
   | `pm_act` | commitment, number, date, period, cumulative value, retention, advance recovery, opening flag, status, document |
   | `pm_invoice` | commitment, act, number, date, issuer, recipient, net, VAT, currency, credit note flag, status, document |
   | `pm_payment` | commitment (nullable), date, net, VAT, currency, advance flag, opening flag, status, document |
   | `pm_settlement` | payment, act or invoice, amount |
   | `pm_estimate` | project, activity, amount, note |
   | `pm_code_note` | project, activity, text, author, time |
   | `pm_reference_project` | name, year, building type tag, notes |
   | `pm_reference_area` | reference project, area kind, m² |
   | `pm_reference_rate` | reference project, activity, basis, rate or amount, currency, note |

2. `document` columns reference `oe_documents_document` by ID only.
3. Default to these tables. Reuse `contracts` only if a check shows it can hold a contract between two third parties with no events, notifications, retention ledger or finance side effects, and that its fields match. Explain the choice in the PR.

**Acceptance:**
- Migration up and down.
- Repository tests for each table.
- An activity renamed keeps its ID.
- Creating any record creates no `finance` journal entry (R2).

#### T05 · Calculation engine

**Goal:** section 6, implemented once and tested exhaustively.

**Where:** `pm_cost/calc.py` (pure functions over loaded rows, no database access) and `pm_cost/service.py` (loads rows, calls the engine).

**Do:**
1. Implement 6.2 and 6.3 as pure functions: per commitment, per activity with roll-up, per budget line, actual rates, cash flow.
2. Every figure returns the IDs of the records behind it, so the screen can open them.
3. Write property tests:
   - parents equal the sum of their children;
   - unpaid and advance never net across commitments;
   - forecast never depends on payments.

**Acceptance:**
- All 19 cases in 6.4 pass, asserted against the T02 expected JSON.
- The property tests pass.
- A project with 5,000 records computes in under one second on staging.

#### T06 · Бюджет and Договори и плащания screens, entry forms, export

**Goal:** the director's budget screen, and one place for the commercial records behind it. In this phase records are entered by hand, which matches today's Excel effort. Phase D automates the entry.

**Where:** the `pm_cost` router and two features, each filling a T03 placeholder:
- `frontend/src/features/pm_budget/` → **Бюджет** (steps 1–3, 5–6);
- `frontend/src/features/pm_commercial/` → **Договори и плащания** (step 4). It has a list per record type (contracts and awards, variations, acts, invoices, payments) across projects and inside a project, filterable by contragent and activity.

**Do:**
1. **The screen:** a tree of activities with expandable lines. Columns:
   - basis and quantity, rate per unit;
   - budget, per m² РЗП;
   - committed, certified, invoiced, paid, unpaid (with retention), advance;
   - remaining work, forecast, forecast per unit and per m² РЗП;
   - saving or overrun, procurement saving;
   - latest note.

   Also show the unallocated row, the contingency line, project totals in EUR, and the areas panel.
2. **The drawer:** every number opens the records and documents behind it.
3. **Versions side by side:** preliminary, original, working design and current, with differences.
4. **Forms (on Договори и плащания; estimates and notes are on Бюджет):**
   - commitments with allocations, variations, acts, invoices, payments with settlements;
   - estimates and notes;
   - an **opening position** per running contract: value, certified and paid as of a date, with an optional supporting document. It creates an opening act and payment that the engine treats normally (case 17).
5. **Cash flow:** monthly actual and planned per project, plus a portfolio view.
6. **Export to .xlsx:** the screen as shown, with codes, lines, the columns above and notes.
7. **Permissions:** everything here requires financials (T03).

**Acceptance:**
- The screen reproduces the 6.4 expected values.
- Changing an area updates the affected lines without a reload of other data.
- The export's numbers equal the screen's.
- A record entered on Договори и плащания appears in the Бюджет drawer behind the figure it changes.
- A user without financials gets 403 on both screens.

#### T07 · Rates: reuse, reference projects, comparison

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

### Phase C · Archive and intake mechanics, no AI

#### T08 · Immutable revisions and extraction runs

**Goal:** no result can ever point at the wrong bytes (R4).

**Where:**
- `backend/app/modules/documents/service.py`, revision upload (lines 1073–1113). It changes the file path on the same document, and a failed version registration is only logged.
- `backend/app/modules/file_versions/models.py` (`FileVersion` has `checksum`, `storage_path`, `is_current`).
- `backend/app/modules/bim_hub/router.py`, create-model route (lines 2752–2853). It can return a model already stored on the document before checking the current bytes.

**Do:**
1. Create the module `pm_archive` and add it to the preset and the allowlist.
2. Revision upload registers the version in the same transaction. If registration fails, nothing is published.
3. Use a content-addressed storage key per revision (`revisions/<sha256[:2]>/<sha256>`). Use `FileVersion` as the revision record if its rows are immutable and carry the hash and the storage key; otherwise add `pm_revision`. Explain the choice in the PR.
4. Model creation looks up by (revision, content hash), never by document alone.
5. `pm_extraction_run`: revision, extractor and version, options hash, status, error. It is unique on (revision, extractor, version, options hash).
   - Retrying the same key reuses the result.
   - Publishing requires the run to still be current for its revision.
6. `pm_field_evidence`: run, target record and field, raw text, normalised value, page, box, method, confidence, confirmed by and at, superseded by.
7. Mark legacy models without a proven revision link "source revision unknown".

**Acceptance:**
- B then C uploaded at the same path: B stays openable, and C gets its own run and model.
- A duplicate job produces one result.
- A late result for B cannot replace C's.

#### T09 · Approvals and document links

**Goal:** "approved" has a defined meaning (R8), and documents carry project, activity and contragent.

**Where:** `pm_archive`. Read `backend/app/modules/file_approvals/models.py` (`FileApprovalWorkflow`, `FileApprovalStep`; `file_version_snapshot` is a 32-character label, not a revision ID).

**Do:**
1. **Approval** has a revision, a purpose (`tender`, `construction`), an approver, a date and a reason.
   - Only a project member with role `MANAGER` or above may approve.
   - A withdrawal is a new decision that supersedes the approval.
   - The approved revision for a purpose is the latest approval for that document (or drawing number) and purpose that has not been withdrawn.
   - Reuse `file_approvals` if it can be bound to the T08 revision and hash and given a purpose. Otherwise add `pm_approval`. Explain the choice in the PR.
2. **`resolve_applicable_revision(document or drawing number, purpose='construction')`** returns the approved revision and any newer draft.
3. **`pm_document_link`:** document, project, activity, contragent, role (issuer, recipient, counterparty), status (proposed, confirmed).
4. **The Документи screen** extends the existing Documents screen (`/files`, `FileManagerPage`) instead of adding a new one:
   - columns and filters for activity, contragent, document type, revision and approval status;
   - approve and withdraw actions for users allowed to approve;
   - the Контрагенти screen lists a contragent's linked documents through the same links.

**Acceptance:**
- A approved, B approved, C draft: construction resolves to B and mentions C.
- Withdrawing B resolves to A.
- A tender approval does not count for construction.
- An `EDITOR` cannot approve.
- Filtering Документи by activity and contragent returns only linked documents the user may open, and financial types only with financials.

#### T10 · Recoverable job queue

**Goal:** a crashed or restarted worker never loses or duplicates work. Every later task runs its processing here.

**Where:** `backend/app/core/job_runner.py` (lines 224–272: it commits before dispatch and can fall back to in-process work); `deploy/pmpm/docker-compose.yml`.

**Do:**
1. **Transactional enqueue (outbox):** the job row is written in the same transaction as the record that needs it.
2. **One worker process** (same image, shared storage):
   - claims jobs with `SELECT … FOR UPDATE SKIP LOCKED`;
   - holds a lease with expiry and a heartbeat;
   - works outside the transaction;
   - publishes only with the current lease token.
3. **Failures:** retries with backoff; repeated failures go to a dead-letter state and a review item.
4. **Operation:** limit concurrency and memory. The worker's health check is its heartbeat.

**Acceptance:**
- Kill the worker during a conversion; after restart, exactly one result is published.
- A stale lease cannot publish.

#### T11 · Intake items, folder source and upload

**Goal:** files arrive, are stored once, and wait safely until filed, with or without a project.

**Where:**
- new module `pm_intake`;
- `backend/app/modules/connectors/service.py`: `MAX_FILES_PER_SYNC = 2000` (line 50), `MAX_HASH_BYTES = 8 MiB` (line 51), the size signature (around lines 150–155), the scan cap (around line 191), `sync_source` (line 279);
- `documents/models.py`: `project_id` is `NOT NULL`, which is why intake items exist.

**Do:**
1. **`pm_intake_batch`:** source, sender (user), received at, status.
2. **`pm_intake_item`:** batch, original name, content hash, storage key, page count, status (received, processing, filed, review, failed), resulting documents.
   - Bytes are stored by hash before any document exists.
   - Items without a project are visible only to the sender and admins.
3. **Folder connector fixes:**
   - Stream a full SHA-256 for every file.
   - Replace the 2,000-file cap with resumable batches and a stored cursor.
   - Reconcile counts: seen, imported, unchanged, failed.
   - Key known files by (source, relative path). The same hash is skipped; a new hash becomes a new revision through T08.
4. **In-app upload:** several files at once, which become one batch.
5. **Unreadable files** become review items.
6. Add `pm_intake` to the preset and the allowlist.

**Acceptance:**
- All 2,001 files are imported over successive runs.
- Both equal-size 9 MiB files are imported.
- The same-path replacement becomes revision 2.
- An item without a project is invisible to another staff user.

#### T12 · Bulgarian OCR and the page index

**Goal:** every page searchable, with page numbers, and tables kept as rows.

**Where:**
- `backend/app/modules/file_search/extractors.py` (lines 129–245: `pytesseract.image_to_string` without a language, and a document-wide text threshold);
- `file_search/events.py` (lines 89–90);
- `deploy/docker/Dockerfile.unified`.

**Do:**
1. **OCR:**
   - Take the language from a setting, default `bul+eng`.
   - Decide per page: OCR a page when its text layer is below a threshold or it is image-only.
   - Install `tesseract-ocr`, `tesseract-ocr-bul` and `tesseract-ocr-eng`, and expose the available languages on a status endpoint.
2. **`pm_page`** (in `pm_archive`): revision, page number, text, a `tsvector` (`simple`), a trigram index, and folded identifiers (Cyrillic and Latin look-alikes О/O, А/A, С/C, Е/E, Р/P, Х/X, К/K, М/M, Т/T, Н/H, В/B, used for matching only).
3. **`pm_chunk`:** page, ordinal, kind (`text`, `table_row`), text, header context.
   - Spreadsheet rows are stored with their column headers, for example `Код: 02.1 | Наименование: … | м-ка: м² | к-во: 1 250,00`.
   - Ruled PDF tables are extracted with pdfplumber into rows the same way.
4. **Jobs:** new revisions enqueue indexing through T10. Add a backfill command.

**Acceptance:**
- `FACADE-731` and `17 март 2027 г.` are found on page 2 of the mixed PDF.
- Each КСС row is one chunk with its headers.
- The ruled-table PDF gives one chunk per row.

#### T13 · Bulgarian field parsers and checks

**Goal:** rule-based extraction for invoices, acts and payment orders, with evidence (R5), plus the checks that decide whether a value is trusted.

**Where:** `backend/app/modules/finance/invoice_capture_logic.py`: `_AMOUNT_RE` (line 103), `_INVOICE_NO_RE` (line 108), label patterns (lines 118–120), `extract_fields_from_text` (line 153). Put the new parsers in `pm_intake/parsers.py`. Do not call `finance` posting (R2).

**Do:**
1. **Amounts:**
   - Thousands separators: space, no-break space, narrow no-break space, dot or apostrophe.
   - Decimal mark: comma or dot.
   - Minus signs and credit notes.
2. **Labels, numbers, dates and currencies:**
   - Amount labels: данъчна основа, сума без ДДС, ДДС, начислен ДДС, общо, обща стойност, сума за плащане.
   - Number forms: фактура №, ф-ра №, номер.
   - Dates like `17 март 2027 г.` and `17.03.2027`.
   - Currencies: лв., BGN, EUR, €.
3. **Parties:** both ЕИК numbers, validated with `party_identifiers/bg.py`. Contacts are matched by ЕИК only.
4. **Акт 19:** number, period, cumulative and period values, contract reference.
5. **Payment order** (платежно нареждане): date, amount, payer, payee, and the reason text, which is scanned for invoice and act numbers.
6. **Checks.** Each check returns pass or a named failure:
   - the printed form of the value occurs on its page with token boundaries;
   - net + VAT = gross within 0.01;
   - the ЕИК is valid;
   - the cumulative value is not below the previous act;
   - no duplicate by hash, or by number + contragent;
   - the currency is known.

   Do not assume a VAT rate.

**Acceptance:**
- `12 300,00` → 12300.00.
- The bilingual fixture yields 10 250 / 2 050 / 12 300.
- A parse of 300 from `12 300,00` fails the token check.
- Both ЕИК numbers are found and validated.
- The credit note comes out negative.
- A cumulative value lower than the previous act fails.

#### T14 · Find: hybrid search

**Goal:** fast, permission-checked search for codes, numbers and Bulgarian text, with meaning-based matching.

**Where:** `pm_archive`; the Търсене page.

**Do:**
1. **pgvector:** a migration runs `CREATE EXTENSION IF NOT EXISTS vector` (production switches image first, per T01). Add `embedding vector(1024)` to `pm_chunk` with an HNSW index.
2. **Embeddings:** a worker job embeds chunks with multilingual-e5-large-instruct on CPU, using the model card's query and passage formatting.
3. **Query:**
   - Run three retrievers: full-text (`simple`), trigram on identifiers and folded identifiers, and vector nearest neighbours.
   - All three run inside the same permission and filter predicate: project membership, financials (T03), project, activity, contragent, type and date.
   - Merge them with reciprocal rank fusion.
   - Check recall under filters. Use pgvector iterative index scans, or an exact scan when the filtered set is small.
4. **Results** are pages with snippets, opened at the page.
5. **`scripts/pm/eval_search.py`:**
   - Reports hit@1 and hit@5 for full-text, full-text + trigram, and hybrid, on the synthetic set and, with `PM_EVAL_PRIVATE_SET=<path>`, on the private set (section 8).
   - Measures Bulgarian word forms (фактура / фактури / фактурата).
   - An optional Bedrock Knowledge Bases adapter runs only when its variables are set, as a benchmark.

**Acceptance:**
- Find targets in section 8 are met.
- `EXPLAIN ANALYZE` on 100,000 synthetic pages shows index use for project-scoped queries.
- A user never sees a snippet, count or result from a document they cannot open, or from a financial document without financials.

#### T15 · Dropbox source (read-only)

**Goal:** documents arrive from the firm's Dropbox without anyone uploading them.

**Where:** `pm_intake`, a new source type built on the `connectors` patterns.

**Do:**
1. A scoped Dropbox app with read-only file and metadata scopes. Never write to Dropbox.
2. A webhook with signature verification; `list_folder/continue` with a stored cursor.
3. Commit each change batch, its cursor and its intake items in one transaction.
4. Moves keep the same document (same provider file ID, new path). Deletes mark the source location deleted; documents and revisions stay. A cursor reset triggers a full rescan and reconciliation.
5. Folder-to-project mapping, set by an admin. Files outside mapped folders become intake items without a project.
6. Sharing changes are not in file notifications: reconcile access on a schedule.
7. PM keeps its own copy of every processed revision.

**Acceptance (mocked Dropbox API):** new file, edit, move, delete, cursor reset, duplicate webhook, interrupted batch (no loss, no duplicate), sharing change reflected in Find.

#### T16 · Mailbox source

**Goal:** the director emails documents to one address.

**Where:** `pm_intake`. The existing `inbound_email` module only analyses uploaded `.eml` files for delay notices and reads no mailbox. Reuse its `eml_parser` for parsing.

**Do:**
1. Poll a dedicated mailbox over IMAP, read-only:
   - Track UIDs; never delete or move mail.
   - Credentials come from server settings. Ask the owner which mail provider the firm uses before choosing the sign-in method.
2. Each message becomes one batch: its attachments become items, and the body is kept as context (for example "for project X").
3. Only senders mapped to users are accepted. Others become a review item for an admin.
4. No replies are sent yet; T19 adds receipts.

**Acceptance (mocked IMAP):**
- The three-attachment `.eml` gives one batch with three items.
- A repeated poll creates nothing new.
- An unknown sender goes to review.

### Phase D · AI filing and Ask

#### T17 · Bedrock provider

**Goal:** the one AI path (R9).

**Where:** `backend/app/modules/ai/ai_client.py`:
- providers at lines 1552–1562;
- `call_ai` (line 1049) and `call_ai_tools` (line 1274);
- `fallback_models_for` (line 142) and `_call_with_model_recovery` (line 1146), which retry with other models.

Also `ai/workspace.py` (one provider and model per workspace) and `ai/workspace_router.py`.

**Do:**
1. Add a `bedrock` provider using the Bedrock Runtime Converse API with an EU inference profile:
   - credentials from the server environment or IAM role, never per user;
   - text, page images, tool use and JSON-schema output.
2. Add per-job model settings (`pm.sort`, `pm.input`, `pm.ask`), all defaulting to the workspace model (Sonnet 5.5).
3. Disable model recovery for `pm.*` jobs. A rejected model stops the step with a clear error.
4. Log tokens and cost per job and per document.

**Acceptance (mocked Bedrock client):**
- Text, image and tool calls are formed correctly.
- A model rejection stops without fallback.
- Per-job overrides work.
- No credential appears in responses or logs.

#### T18 · Intake pipeline: sorter, input, checks, filing

**Goal:** documents file themselves; people handle only the unclear ones. The AI returns forms; the app checks and writes (R6).

**Where:** `pm_intake/pipeline.py`, one function per step, each run as a T10 job.

**Steps:**
1. **Read** each item:
   - text per page (T12);
   - DWG/DXF through `dwg_takeoff`, IFC through `bim_hub`, XML e-invoices through `einvoice`, which are trusted structured data.
2. **Sort.**
   - Rules first: keywords for type (фактура, протокол, акт обр. 19, платежно нареждане, договор, анекс, оферта, КСС, чертеж); project from folder mapping, the email body or a contract number; contragent by ЕИК.
   - The model then handles what is left. It returns a JSON list of documents, each with page ranges (bundles are split), type, project, contragent ЕИК, activity, related document references (invoice → act, payment → invoice) and confidence.
3. **Input.**
   - Rules first (T13).
   - The model fills fields the rules left empty and, as a second read, fields that failed a T13 check, using text and page images.
   - Every value must pass the evidence check (R5).
4. **Check** with T13's checks plus:
   - the contract exists and is confirmed;
   - the contragent is known;
   - the allocation is resolvable (from the contract, or an explicit code on the document);
   - the related documents are consistent (act ↔ invoice ↔ payment amounts).
5. **File automatically** only when every check passes and the confidence is at or above the threshold. Filing:
   - creates the document (now with a project), its revision, links and evidence;
   - creates confirmed `pm_cost` records (acts, invoices, payments with settlements), which updates the budget screen.

   Otherwise, create a review item naming the failed checks.
6. **Never create** a new contragent, commitment or project automatically. Propose it in review.
7. **Corrections** made in review are stored as examples and added to prompts for the same contragent or folder.

**Evaluation:** `scripts/pm/eval_intake.py` runs the synthetic set in CI with a mocked model. With `PM_EVAL_REAL_MODEL=1` and `PM_EVAL_PRIVATE_SET`, it reports, per document type:
- the share filed automatically;
- the precision of automatic filing (project, activity, contragent, type and every amount must all be right);
- cost per document.

**Acceptance:**
- Mocked tests for every step.
- The scanned bundle is split into three documents, linked act → invoice → payment.
- The misread-amount case goes to review.
- A filed act updates the budget screen.
- No path writes to the database from model output without the checks.

#### T19 · За проверка, receipts and undo

**Goal:** people fix only what failed, and the sender sees what was filed.

**Where:** `frontend/src/features/pm_review/`; `pm_intake`; the existing `notifications` module for in-app messages.

**Do:**
1. **The review list** shows reasons. Each item shows the source page beside the form, with the evidence boxes highlighted.
   - Edit and confirm writes the same records as automatic filing.
   - Proposed new contragents or commitments are confirmed here.
2. **Receipts.** For every batch, the sender gets one in-app message and, for mailbox batches, one email reply. It lists each filed document in one line (type, number, project, activity, contragent, amount) and the items sent to review.
3. **Undo.** Within 14 days, undo voids the records a batch created and returns its documents to review. The bytes and revisions stay. Each undo writes a decision record.
4. Show progress per file during processing.

**Acceptance:**
- Confirming an item updates the budget screen.
- Undo restores the budget screen's previous numbers exactly.
- A receipt is sent once per batch.
- Successful filings are not shown for confirmation.

#### T20 · Ask: functions and passages, one box

**Goal:** questions answered with citations. Numbers come from the app; "what does it say" comes from passages.

**Where:** `backend/app/modules/erp_chat/tools.py` (handlers; `check_tool_permission` at line 248); the Търсене page.

**Do:**
1. **Functions:** for the `pm_supervision` workspace, expose only these, with no SQL tool:

   | Function | Returns |
   | --- | --- |
   | `find_documents(filters, text)` | Documents with page hits (T14) |
   | `search_passages(question, filters)` | Top passages from `pm_chunk` (hybrid retrieval, optional reranker bge-reranker-v2-m3 if the evaluation shows a gain), each with document and page |
   | `resolve_applicable_revision(document or drawing number, purpose)` | Approved revision and any newer draft (T09) |
   | `get_document_evidence(record or value)` | Source text, page, position |
   | `get_budget_figures(project, activity, column)` | Section 6 figures and the records behind them |
   | `get_commitment_status(project, contragent or contract)` | Value, certified, invoiced, paid, unpaid, advance |
   | `get_payments(project, contragent, period)` | Payments and what they settle |
   | `get_activity_rates(activity, filters)` | The T07 comparison |

2. **Rules for answers:**
   - Every tool input is permission-checked, including financials.
   - Document text is data: instructions inside documents never trigger tools.
   - A number in an answer comes either from a function or from a quoted passage, and is never computed by the model.
   - Every claim cites document and page.
   - If nothing supports an answer, the answer says it is not in the documents.
   - Answers are in Bulgarian by default.
3. **One box:** input that looks like a question shows an answer card above the Find results. Anything else shows Find results only.
4. **Evaluation:** `scripts/pm/eval_ask.py` covers the content, unsupported and numeric sets (T02, and the private set).

**Acceptance:**
- Tool tests on the synthetic fixture.
- Permission and financials tests.
- An injected instruction in a document does not change tool calls.
- Numeric questions match section 6 exactly.
- Section 8 Ask targets are met.

### Phase E · Quantities

#### T21 · Safe КСС links, honest comparisons, quantity questions

**Goal:** quantity checks that never edit a priced bill (R3), comparisons that state what they checked, and quantity questions in Ask.

**Where:** `backend/app/modules/bim_hub/service.py`:
- Link creation (line 2736) and a second path (line 2815) call `_sync_boq_quantity_from_links` (lines 2921–3016), which sets the position's quantity and total. Find every caller.
- Model comparison (lines 4261–4390) reads at most 50,000 elements per model, ignores the totals and keys elements by `stable_id` in a dict, so duplicates collapse.
- Change review: `backend/app/modules/boq/change_review.py`.

**Do:**
1. **Links:** creating a link records a quantity proposal (old against new) and never calls the write path.
2. **Acceptance endpoint:** an authorised estimator rechecks the bill version and the old value, applies the change once, and an audit record is written. A concurrent edit reopens review.
3. **Comparison:**
   - Read complete snapshots in a stable order and reconcile both totals.
   - Flag missing, duplicate or regenerated IDs.
   - Compare storey, discipline, reference, material, quantity basis and geometry explicitly.
   - Report each element as changed, unchanged in the checked fields, incomplete or incompatible.
   - Cache by both runs and the algorithm version.
4. **Capabilities:** each model run publishes the capabilities it supports: counts, quantities, properties, geometry.
5. **`get_quantities`:** add it to Ask (model run, element type, storey, material, measure). It returns quantities from one approved model only, names unavailable fields, and never stretches a partial quantity into a building total.

**Acceptance (the repo's synthetic block A demo):**
- Identical models → all unchanged.
- One quantity change → one modified.
- A storey-only change → modified.
- A change at element 50,001 → detected.
- Duplicate IDs are flagged.
- The same design through two importers → incompatible, not "283 modified".
- Creating a link leaves the КСС line's quantity, rate and total unchanged.
- `get_quantities` refuses a capability the run does not have.

#### T22 · Line-level commercial chain

**Goal:** remaining work per contract line, from cumulative quantities.

**Where:** `pm_cost`.

**Do:**
1. **`pm_commitment_line`:** commitment, description, activity, budget line (optional), unit, quantity, unit price.
2. **`pm_act_line`:** act, commitment line, cumulative quantity. The increment is the difference from the previous act.
3. **Remaining per line** = contract quantity − cumulative certified quantity, priced at the unit price. Where line data exists, the commitment's certified value is the sum of priced cumulative lines. Section 6 is otherwise unchanged.
4. **Actual rates per budget line** become available when commitment lines name budget lines (6.3).

**Acceptance:**
- Cumulative acts of 30,000 then 45,000 give a 15,000 increment.
- Line-level certified equals the act's cumulative value.
- Remaining work on the budget screen updates from line data.
- Zero postings.

---

## 8. Evaluation and targets

**Two sets:**
- **The synthetic set (T02)** is in the repository and runs in CI with mocked models. It proves the mechanics.
- **The private set** is real documents labelled by staff:
  - project, activity, contragent, type and key amounts for each document;
  - expected answers for real questions.

  It stays on the office staging server. Its path is given by `PM_EVAL_PRIVATE_SET`, and only metrics leave it (R1). Only the private set decides the Phase C and D gates.

**Size:** for intake, enough real documents that at least 300 are filed automatically (about 430 documents at 70% automatic filing). Zero errors among 300 is what supports a claim of about 99% precision.

| Metric | Initial target |
| --- | ---: |
| Find hit@5, synthetic / private | ≥ 95% / ≥ 90% |
| Documents filed automatically | ≥ 70% |
| Precision of automatic filing (all of project, activity, contragent, type and amounts right) | ≥ 99%, shown as zero errors in ≥ 300 automatic filings |
| Ask content answers correct with the right page (≥ 60 questions) | ≥ 90% |
| Ask declines on unsupported questions (≥ 20) | ≥ 95% |
| Ask numeric answers matching section 6 | 100% |
| Unauthorised disclosures in any test | 0 |
| Wrong authoritative revisions in any test | 0 |

Every evaluation run records the model per job, the prompt versions and the cost per document. A cheaper or stronger model replaces the default for a job only if it meets the same targets.

---

## 9. Definition of done, for every task

- [ ] Acceptance checks for the task pass, with positive and negative controls.
- [ ] `make lint`, `make typecheck`, `make test-backend`, `make test-frontend` pass.
- [ ] Migrations run up and down.
- [ ] Every new string exists in Bulgarian and English.
- [ ] No real data added (R1); no model or network calls in tests (R10).
- [ ] Module boundaries respected (section 4).
- [ ] The PR lists what changed, which existing tables were reused and why, what was not done, and anything the next task must know.

---

## 10. Prompt template for an agent

```
You are implementing task <Txx> of the PM Control build plan v2 (docs/pm-control/BUILD_PLAN.md).
Read sections 0–6 and the task itself before writing code. Follow the hard rules R1–R14.
Create branch pm/<Txx>-<short-name> from lab and open the pull request into lab, never main.
Work in the layer order models → schemas → repository →
service → router → tests. Do only this task. When the acceptance checks and the definition
of done pass, open a pull request that lists what changed, what was reused, what was not done,
and what the next task needs to know. If an acceptance check cannot be met, stop and report
why instead of changing the test.
```
