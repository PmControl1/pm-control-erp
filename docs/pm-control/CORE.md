# PM Control build plan · Core

Plan v2.2 · 14 December 2026 · work branch `lab` · baseline commit `8d29f02`

**Every task reads this file first.** Then read your task's file in [`tasks/`](tasks/), and the shared files its header lists: [`budget-rules.md`](budget-rules.md) and [`evaluation.md`](evaluation.md). Do not read the other task files. [`BUILD_PLAN.md`](BUILD_PLAN.md) is the owner's overview; you do not need it.

Line numbers refer to commit `8d29f02`. If they have drifted, find the code by the symbol names given.

---

## 1. What we are building

PM Project Management supervises construction projects for investors. The director tested the full ERP and found it too complex. What he needs:

- one central place where documents land, tracked by **project**, **activity code** and **contragent**;
- search and questions over those documents, with the source page shown;
- extraction from PDF, DWG/DXF and IFC;
- **an equivalent of his budget workbook**: budgets per activity code with their own measurement bases, price per unit and per m² of РЗП, preliminary and working-design versions, committed, certified, paid, unpaid, remaining work, forecast, overrun and saving, contingency, monthly cash flow, tender comparison, notes, Excel export;
- **reuse of actual rates**: start a new budget from a finished project's rates per code and adjust them, and compare one activity's cost across projects.

**Principle: automate the workflows the firm already has. Add no new steps and no new complexity for staff.**

**Quality first.** When a technical choice is open (which model, which embedding, which OCR engine, which retrieval method), it is settled by measuring the candidates, and the best one wins. Cost and hardware are recorded but never decide (R15).

**Navigation: one screen per job.** OCE has 154 screens in 30 sidebar groups, and many do the same job. Staff see 13 sidebar items, in this order: Търсене, Обекти, Документи, Бюджет, Договори и плащания, Контрагенти, Чертежи и модели, КСС, Надзор, График, Снимки и дневник, Срещи, За проверка. Every other screen stays installed but hidden. The full table is in [T03b](tasks/T03b-sidebar-and-tabs.md).

### Not in scope

- Importing or parsing the director's old workbooks. Past projects' rates are typed or pasted into reference tables (T07).
- AI-generated budgets and similarity search across projects. They come later, once several finished projects are in the system.
- Location, digital-twin or progress-monitoring dimensions.
- Removing OCE modules. Everything else stays installed and hidden (T03a, T03b).
- Sidebar items beyond the 13 above, or showing an OCE screen that duplicates one of them.
- Microservices beyond the one models service (section 5), a separate graph database, a multi-agent framework, model-written SQL.
- Automatic edits to a priced КСС or BOQ; accounting postings for supervised projects.

---

## 2. How to work

1. **One task at a time, in order.** One task = one branch (`pm/T06a-budget-screen`) = one pull request. Do not start the next task until the current task's acceptance checks pass.
2. **Work on `lab`.** Branch from `lab` and open every pull request into `lab`. `main` is production: never push to it or open a pull request into it. Only the owner merges, and only the owner promotes `lab` to `main`.
3. **If you run on the owner's machine:**
   - The lab stack is the Compose project `pmpmlab` (folder `C:\Users\User\pm-control-erp-lab`, app at http://localhost:8081). Production is the project `pmpm` (folder `C:\Users\User\pm-control-erp`). Never run git or docker commands in the production folder, and never touch the `pmpm` containers or volumes.
   - Before any `docker compose` command, run `docker compose config` and check that its first line is `name: pmpmlab`. If it is not, stop and report.
   - Never run `docker compose down -v`, `docker system prune`, `docker volume rm`, `wsl --shutdown`, or restart Docker.
   - The shell is Windows PowerShell 5.1, which has no `&&`. Run one command per line.
4. **Read `DEVELOPING.md` before the first task.** It explains the module loader, the two frontend systems, locales and migrations.
5. **Backend layer order:** models → schemas → repository → service → router → tests. Scaffold a module with `make module-new NAME=...`; `backend/app/modules/boq/` is the worked example.
6. **Frontend:** pages under `frontend/src/features/<name>/` need an explicit import and route in `frontend/src/app/App.tsx`. Navigation goes through the workspace in `frontend/src/app/layout/workspaces.ts` (T03b).
7. **Strings:** every new UI string in Bulgarian and English. Use `scripts/i18n.py add KEY --en "..."` then `scripts/i18n.py set KEY --lang bg "..."`. Never hand-edit the locale bundles. Before adding the first string, check which locale bundles the i18n checks in CI require, and satisfy them.
8. **Migrations:** `make migrate-new MSG="..."`. Check `make migrate` and `make migrate-down` on a clean and on an upgraded database.
9. **Before opening a PR:** `make lint`, `make typecheck`, `make test-backend`, `make test-frontend`, plus the task's acceptance tests, each with positive and negative controls.
10. **Harness checks are append-only.** CI's `harness-guard` job fails any PR that edits or removes lines in existing harness checks. Add new checks; never change old ones. Behaviour for workspace profiles other than `pm_supervision` must stay as it is.
11. **If an acceptance check cannot be met,** stop and report what blocks it. Never weaken or delete a test to get green.
12. **Keep the PR small.** If a task grows past what one reviewer can check in an hour, split it and say so in the PR.
13. **Module boundaries (section 5) are enforced in review.** `pm_cost` must not import `pm_archive` or `pm_intake`.

---

## 3. Hard rules for every task

| # | Rule |
| --- | --- |
| R1 | **No real project data in the repository.** Fixtures are synthetic and generated in code (T02). Do not copy codes, names, layouts, rates or amounts from any real workbook, invoice or drawing, and do not model "synthetic" files on a real project. The firm's activity catalogue, reference rates and the private evaluation set ([evaluation.md](evaluation.md)) exist only on the office deployment. |
| R2 | **Zero postings for supervision.** Nothing in `pm_*` may call `finance` posting (`invoice_capture_service.py`, method `post`, lines 435–508, creates a journal entry and a payable). |
| R3 | **No silent bill edits.** A suggestion, link or comparison never writes quantity, rate or total on a priced КСС/BOQ line. Only an explicit acceptance by an authorised estimator can (T21). |
| R4 | **Immutable revisions.** Every result points to the fixed bytes (content hash) of a specific revision. A revision is never overwritten (T08). |
| R5 | **Evidence for every extracted value:** raw printed text, page, position, method (rule, OCR, model, manual), and who confirmed it. A value that cannot be found in its source is not accepted. |
| R6 | **The application computes every total and writes every record.** A model returns a filled form or chooses which app function to call. It never adds up numbers, never writes SQL and never writes to the database. |
| R7 | **Permissions are checked in the backend** on every request, including search snippets, counts, previews, exports, chat history and AI tool inputs. Hiding a menu item is not access control. |
| R8 | **Approved and latest revisions are different things.** Answers use the revision approved for the purpose (construction by default) and mention a newer draft. |
| R9 | **Language models: Claude on Amazon Bedrock (EU) only, configured once by the owner** (T17). Every job starts on Claude Opus 5.5; a job moves to another Claude model only if that model meets the same targets on the private set ([evaluation.md](evaluation.md)). A provider or model failure stops the step; it never falls back to another provider or model. Local models (embeddings, reranker, OCR engines) run in the models service (section 5); they never answer questions or write records. |
| R10 | **Tests never call a real model, local or remote, or a real external service.** Mock them. Real-model evaluation runs only through `scripts/pm/eval_*.py`, by hand, with `PM_EVAL_REAL_MODEL=1`. |
| R11 | **Bulgarian first.** Bulgarian UI, Bulgarian document parsing (labels, number and date formats), Cyrillic OCR. English stays available. |
| R12 | **Hide, don't delete.** Do not remove modules, routes or tables to simplify. |
| R13 | **Do not touch licence, About or attribution pages or links** unless the owner asks. Leave them exactly as they are. |
| R14 | **Balances are computed per commitment, then added up** ([budget-rules.md](budget-rules.md)). Never compute unpaid, advance or remaining work from totals that net different contractors against each other. |
| R15 | **Quality decides.** Never pick a weaker model, method or library to save cost, memory or hardware. When a choice is open, settle it by measurement ([evaluation.md](evaluation.md)) and say in the PR what was measured. Record cost and resource use; do not optimise for them unless the owner asks. |

---

## 4. Glossary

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
| Certification mode | How a contract's work is certified: `acts` (Акт 19 protocols) or `invoices` (for example design or supply contracts) |
| Gross payment | What left the bank. Net and VAT are derived from it ([budget-rules.md](budget-rules.md) 6.1) |
| Opening position | A running contract's certified and paid amounts (and retention held) as of a date, typed once when a project starts in PM Control |
| Reference project | A past project kept only as areas and rates per activity, for comparisons and new budgets |
| Intake item | A received file waiting to be filed; it may not have a project yet |
| Sorter step / input step | The two AI steps of intake: decide where a document goes; fill its form |
| Archive filing | Storing a document with its project, contragent, type and links |
| Commercial confirmation | Turning extracted values into `confirmed` `pm_cost` records that change budget figures |
| Models service | The separate container that runs local models (embeddings, reranker, OCR engines) |

---

## 5. Architecture

One application, one PostgreSQL database, one worker process, and one **models service**. Three new backend modules:

| Module | Owns | May import |
| --- | --- | --- |
| `pm_cost` | Activity catalogue, project areas, budgets and lines, commitments, variations, acts, invoices, payments, settlements, estimates, notes, reference projects and rates, the ЕИК index of contragents, the calculation engine, the budget screen API | existing `projects`, `contacts`, `documents` (by ID only), `core` |
| `pm_archive` | PM revision metadata (reusing `file_versions` where it fits), approvals (reusing `file_approvals` where it fits), document links, extraction runs, field evidence, the page and chunk index, Find | `pm_cost` (activity IDs), existing `documents`, `file_versions`, `file_approvals`, `file_search`, `bim_hub`, `dwg_takeoff`, `cad` |
| `pm_intake` | Sources (folder, upload, Dropbox, mailbox), intake items and batches, the pipeline, review items, receipts | `pm_cost`, `pm_archive`, existing `connectors`, `einvoice`, `ai` |

Ask extends the existing `erp_chat` module with fixed functions that call `pm_cost` and `pm_archive` services.

- **Deployment setting:** the active workspace profile (`pm_supervision`) and the screens an admin has switched on are stored once for the whole deployment (T03a), not per user.
- **Frontend:** workspace profile `pm_supervision`; new pages under `frontend/src/features/pm_*/`.
- **Language models (R9):** Claude Opus 5.5 on Amazon Bedrock through an EU cross-region inference profile, for every job at first. Confirm the profile IDs in the Bedrock console.
- **Models service:** a separate container on the same server, created in T14b. It serves embeddings and reranking, and later any OCR engine that beats Tesseract, over the stack's private network. The application image never loads ML models or their libraries (`backend/pyproject.toml` already keeps torch out of it). The models service uses the server's GPU, and has a CPU mode for development. Tests mock it (R10).
- **Search:** PostgreSQL full-text search (`simple` configuration), `pg_trgm` for identifiers, and `pgvector` for meaning-based matching, all in one database so permission filters run in the same query. The embedding model and the reranker are chosen by measurement ([evaluation.md](evaluation.md)); the starting embedding model is multilingual-e5-large-instruct, at 1024 dimensions.
- **pgvector:** required on staging, production and CI's main backend and harness databases (T01, T14b). CI's `backend-pg` job runs an embedded PostgreSQL without it, so the vector table is created only where the extension exists, and Find falls back to full-text and trigram there.
- **OCR:** PDF text layer first, then an OCR engine page by page. Tesseract `bul+eng` is the first engine; the engine is a setting, so a better one can replace it (T12).
- **Storage:** keep `STORAGE_BACKEND` (`backend/app/core/storage.py`). Every processed revision's bytes are stored under a content-addressed key.
- **Server:** the office deployment moves from the current laptop to a dedicated Linux server with a GPU. The owner chooses the machine. Design for it, not for the laptop.

---

## 6. Stop and report immediately

Stop and report if any change could disclose a document to an unauthorised user, lose an approved source, show a wrong revision as authoritative, present an incomplete quantity as complete, net balances across contractors, or change a priced bill or ledger.

---

## 7. Definition of done, for every task

- [ ] Acceptance checks for the task pass, with positive and negative controls.
- [ ] `make lint`, `make typecheck`, `make test-backend`, `make test-frontend` pass.
- [ ] Migrations run up and down.
- [ ] Every new string exists in Bulgarian and English, plus any locales the i18n checks require.
- [ ] No real data added (R1); no model or network calls in tests (R10).
- [ ] Module boundaries respected (section 5).
- [ ] Existing harness checks unchanged (section 2.10).
- [ ] The PR lists what changed, which existing tables were reused and why, what was measured (R15), what was not done, and anything the next task must know.
