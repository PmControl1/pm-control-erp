# PM Control: build plan for coding agents

Version 2.2 · 14 December 2026 · work branch `lab` · baseline commit `8d29f02`

This is the owner's overview. **Agents do not read this file.** Each agent reads [CORE.md](CORE.md), its own task file, and the shared files that task lists, so it sees only what its task needs.

| File | Contents | Read by |
| --- | --- | --- |
| [CORE.md](CORE.md) | What we are building, scope, how to work, hard rules R1–R15, glossary, architecture, stop conditions, definition of done | every task |
| [budget-rules.md](budget-rules.md) | The budget calculation rules (6.1–6.3) and acceptance cases 1–25 (6.4) | T02, T04a, T05, T06a, T06b, T07, T13, T18a, T20, T22 |
| [evaluation.md](evaluation.md) | Evaluation sets, how model and method choices are made, targets, auto-confirmation | T02, T12, T14a, T14b, T17, T18a, T18b, T19, T20 |
| [tasks/](tasks/) | One file per task, in order | that task only |

---

## Prompt for an agent

```
You are implementing task <Txx> of the PM Control build plan v2.2.
Read docs/pm-control/CORE.md, then docs/pm-control/tasks/<Txx file>.md, then the shared
files its header lists. Do not read the other task files.
Follow the hard rules R1–R15. Create branch pm/<Txx>-<short-name> from lab and open the
pull request into lab, never main. Work in the layer order models → schemas → repository →
service → router → tests. Do only this task. When the acceptance checks and the definition
of done pass, open a pull request that lists what changed, what was reused, what was
measured, what was not done, and what the next task needs to know. If an acceptance check
cannot be met, stop and report why instead of changing the test.
```

---

## What changed from v2.1

**Structure**
- **Split into files.** An agent now reads 16,000–34,000 characters for its task, instead of the whole 65,000-character plan, and none of it is other tasks. Every rule, case and task step from v2.1 is kept unless a change below replaces it.
- **Four tasks split** so each PR can be reviewed in an hour: T03 → T03a, T03b; T06 → T06a, T06b; T14 → T14a, T14b; T18 → T18a, T18b. **One task added:** T04b, the Номенклатури screen. The numbers of all other tasks are unchanged.

**Quality first (R15)**
- Every open technical choice is settled by measurement on the private set; cost and hardware never decide.
- Every Claude job starts on **Opus 5.5** and moves to a smaller model only if it matches Opus on every target (R9).
- **Hybrid search from the start**, with the embedding model and the reranker chosen by measurement among several candidates (evaluation.md 8.2).
- OCR quality is measured, and the OCR engine is a setting, so a better engine can replace Tesseract.
- Local models run in their own **models service** container, which gets the server's GPU. The application image stays free of ML libraries.
- The office deployment moves to a **dedicated Linux server with a GPU** (see below).

**Fixes from the review of v2.1** (each checked against the code)
- **Budget rules:**
  - payments are recorded gross; net and VAT are derived, never assumed;
  - contracts have a certification mode (`acts` or `invoices`), so invoice-only contracts work, including their opening positions;
  - opening positions can carry retention held;
  - approved budget versions keep their area quantities when areas change later;
  - a commitment's unpaid and advance are distributed to its activities so they always add up (D1);
  - cases 20–25 added; case 6 now names its certification mode; case 13 now says it is a draft version.
- **Contragents** are matched through a validated, unique ЕИК index (`pm_contragent_eik`), since contacts only have a free-text VAT field.
- **Номенклатури (T04b):** the activity catalogue and area kinds can be maintained in the app. Without it, the Phase B gate could not be run.
- **Workspace (T03a):** the active profile is stored once for the deployment, because today it is stored per user.
- **КСС without financials** returns 403 everywhere, exports included, instead of stripping prices across about 50 BOQ routes.
- **Надзор** queries only the issue sources whose modules are enabled.
- **pgvector:** CI's backend and harness databases switch to the pgvector image; the embedded database in `backend-pg` keeps working without it.
- **Backups:** T01 extends the existing `backup.sh` and `restore.sh` instead of writing new ones; T10 makes them stop the new worker too.
- **Revisions:** T08 adds routes that serve a specific revision's bytes, since the existing download always serves the latest.
- **Job queue:** T10 moves CAD/BIM conversion off in-process background tasks.
- **Bedrock (T17):** exempt from the workspace API-key check, called off the event loop, structured output through forced tool choice.
- **Auto-filing is split in two.** Archive filing (project, contragent, type, links) runs automatically once its gate is met. Commercial confirmation (records that change budget figures) is earned per document type: drafts wait for one-click confirmation, every confirmation builds a shadow record, and the owner switches a type on once it shows zero errors in 600 (evaluation.md 8.4).
- **Undo** is refused when later confirmed records depend on the batch.
- **Dropbox:** PM Control alone decides access; a mapped folder that becomes unreachable stops ingestion and raises an admin item.
- **КСС links:** T21 unifies the `bim_hub` and `boq` link paths instead of adding a third.
- **Harness checks** are append-only (CORE 2.10); the i18n checks are verified before the first string.
- **R13** now says to leave licence, About and attribution pages and links exactly as they are.

**Not taken from the review:** it said the repository was ahead of `8d29f02` at `1cfda16`. `1cfda16` is the `v0.1.0` tag, an older commit (PR #59, 9 December). The baseline stays `8d29f02`.

---

## Open decisions

| # | Decision | Default until decided | Who |
| --- | --- | --- | --- |
| D1 | When one contract covers several activity codes, how are its unpaid and advance shown per code? | Calculated per contract. Unpaid is shown against each code in proportion to what is certified there; the advance in proportion to how payments were split (budget-rules.md 6.3, case 20) | The director, before T05 |
| D2 | Which server, and where (office or an EU data centre)? | A dedicated Linux server with a GPU, in the EU | The owner, before T14b goes to production |
| D3 | Which mail provider the firm uses | Asked in T16 | The owner, at T16 |
| D4 | The private evaluation set: staff label real documents and questions (evaluation.md 8.1) | Model and method defaults stay at their starting values until it exists | The owner, before the Phase C gate |

---

## Phases and gates

| Phase | Tasks | Gate before the next phase |
| --- | --- | --- |
| A. Foundation | T01–T03b | Staging is isolated; a staff user sees exactly the 13 sidebar items; hidden modules return 403; the financials permission hides amounts |
| B. Cost control, no AI | T04a–T07 | Every case in budget-rules.md 6.4 passes. On staging, the owner and the director set up the activity catalogue and area kinds in Номенклатури and enter one running project by hand (outside the repo); the budget screen's totals match his workbook for the same date, or every difference is explained in writing. A new synthetic budget is created from another project's rates |
| C. Archive and intake mechanics | T08–T16 | Every edge case in T08–T16 passes; Find meets its targets (evaluation.md 8.3) with the chosen embedding model and reranker; no result exposes a document the user cannot open |
| D. AI filing and Ask | T17–T20 | evaluation.md 8.3 targets met on the private set. Commercial auto-confirmation is switched on only for document types whose shadow record meets its target |
| E. Quantities | T21–T22 | All T21 controls pass; no test changes a priced bill or creates a posting |

- **Before Phase A,** the owner runs a five-day experiment with staff using the current viewers. Agents do not run it.
- **Before T14b goes to production,** the server (D2) is running and production uses the pgvector Postgres image (T01's `STAGING.md`).

---

## Tasks

| Task | Title | Phase | Also reads |
| --- | --- | --- | --- |
| [T01](tasks/T01-safe-staging.md) | Safe staging | A | — |
| [T02](tasks/T02-synthetic-fixtures.md) | Synthetic fixture generator | A | budget rules, evaluation |
| [T03a](tasks/T03a-workspace-and-permissions.md) | Deployment workspace, API gate and financials permission | A | — |
| [T03b](tasks/T03b-sidebar-and-tabs.md) | The 13-item sidebar and tabbed pages | A | — |
| [T04a](tasks/T04a-cost-data-model.md) | `pm_cost` data model | B | budget rules |
| [T04b](tasks/T04b-nomenclatures-screen.md) | Номенклатури: activity catalogue and area kinds | B | — |
| [T05](tasks/T05-calc-engine.md) | Calculation engine | B | budget rules |
| [T06a](tasks/T06a-budget-screen.md) | Бюджет screen, versions and export | B | budget rules |
| [T06b](tasks/T06b-contracts-and-payments.md) | Договори и плащания, opening positions and cash flow | B | budget rules |
| [T07](tasks/T07-rates.md) | Rates: reuse, reference projects, comparison | B | budget rules |
| [T08](tasks/T08-immutable-revisions.md) | Immutable revisions and extraction runs | C | — |
| [T09](tasks/T09-approvals-and-links.md) | Approvals and document links | C | — |
| [T10](tasks/T10-job-queue.md) | Recoverable job queue | C | — |
| [T11](tasks/T11-intake-items.md) | Intake items, folder source and upload | C | — |
| [T12](tasks/T12-ocr-and-page-index.md) | Bulgarian OCR and the page index | C | evaluation |
| [T13](tasks/T13-field-parsers.md) | Bulgarian field parsers and checks | C | budget rules |
| [T14a](tasks/T14a-find-text-search.md) | Find: text and identifier search | C | evaluation |
| [T14b](tasks/T14b-models-service-and-hybrid.md) | Models service, embeddings and hybrid Find | C | evaluation |
| [T15](tasks/T15-dropbox.md) | Dropbox source (read-only) | C | — |
| [T16](tasks/T16-mailbox.md) | Mailbox source | C | — |
| [T17](tasks/T17-bedrock.md) | Bedrock provider | D | evaluation |
| [T18a](tasks/T18a-intake-rules-pipeline.md) | Intake pipeline: rules, checks and filing | D | budget rules, evaluation |
| [T18b](tasks/T18b-intake-ai-steps.md) | Intake pipeline: model sorter and input | D | evaluation |
| [T19](tasks/T19-review-receipts-undo.md) | За проверка, receipts and undo | D | evaluation |
| [T20](tasks/T20-ask.md) | Ask: functions and passages, one box | D | budget rules, evaluation |
| [T21](tasks/T21-kss-links-and-comparison.md) | Safe КСС links, honest comparisons, quantity questions | E | — |
| [T22](tasks/T22-line-level-chain.md) | Line-level commercial chain | E | budget rules |

Work through them in this order; every task depends only on tasks before it.

---

## The server

The plan is designed for a dedicated Linux server, not the current laptop. As a ballpark: 64 GB RAM, 16 CPU cores, 2 TB NVMe storage, and one NVIDIA GPU with 24–48 GB of memory for the models service (embeddings, reranker, and any OCR engine that beats Tesseract). Language models stay on Bedrock in the EU (R9). Development and CI need no GPU: the models service has a CPU mode, and tests mock it.

---

## History: what v2 changed from v1

- **Budget maths corrected.** Balances are calculated per commitment and then added up; acts and their invoices are no longer counted twice; advances change cash, not cost.
- **Cost control comes first.** The budget screen needs no intake, OCR or AI, so it moves ahead of them (Phase B).
- **The director's rate reuse is covered:** several budget lines per code, each with its own basis linked to the project's areas; a new budget from another project's actual rates; reference rates for past projects, typed or pasted; a comparison of one activity across projects.
- **A firm-wide activity catalogue** with permanent IDs, so codes mean the same thing in every project.
- **Three modules instead of one:** `pm_cost`, `pm_archive`, `pm_intake`.
- **New pieces:** a holding area for documents not yet assigned to a project; approvals by purpose; opening positions for running contracts; a "financials" permission; a mailbox source; a Bedrock provider.
- **Intake:** a sorter step and an input step; the app checks and writes, never the AI; the sender gets a receipt with undo.
- **Search:** one box, two engines. Find is a hybrid search; Ask answers from app functions for numbers and from passages (RAG) for "what does it say".
- **Measured targets** on a private set of real documents that never enters the repository.
- **Navigation (v2.1):** 13 sidebar items, one per job, instead of v1's three. They include the supervision screens the firm uses (Надзор, График, Снимки и дневник, Срещи). Duplicate screens stay hidden.
