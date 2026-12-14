# T04a · `pm_cost` data model

**Phase B** · depends on: T03a · also read: [budget-rules.md](../budget-rules.md) · branch `pm/T04a-cost-data-model`

**Goal:** the tables for activities, areas, budgets and commercial records.

**Where:** `backend/app/modules/pm_cost/` (created in T03a). Read first:
- `costmodel/models.py`. `CostCodeList`, at line 516, is per project and stores entries as JSON, so it cannot give permanent IDs.
- `contracts/models.py` (`Contract`, `ContractLine`, `ProgressClaim`) and `contacts`.
- `contacts/models.py`: a contact has only a free-text, unindexed `vat_number` (`String(50)`, line 43). It has no ЕИК field.
- `backend/app/core/party_identifiers/bg.py` (ЕИК validation, lines 53–130).

**Do:**
1. Create these tables:

   | Table | Key fields |
   | --- | --- |
   | `pm_activity` | permanent ID, code, name, parent, sort order, active, replaced_by. A rename keeps the ID; a split creates new activities and records `replaced_by` |
   | `pm_area_kind` | firm list of area kinds (РЗП with basement, garage, ground floor, offices, roof, landscaping, rentable, other) |
   | `pm_project_area` | project, area kind, label, m² |
   | `pm_project_settings` | project, currency, РЗП area kind, building type tag, start and end dates, complete flag |
   | `pm_budget_version` | project, name, kind (preliminary, original, working design, current), status (draft, approved), approved by and at, РЗП area at approval, created from (project version or reference project) |
   | `pm_budget_line` | version, activity, label, basis (area kinds summed, or quantity + unit), basis quantity stored at approval, rate, typed amount, rate source and source rate at copy time, note. Several lines per activity allowed |
   | `pm_contingency` | version, percentage |
   | `pm_commitment` | project, kind (contract, award, direct), certification mode (`acts`, `invoices`), number, date, contragent, PM role (party, observer), value, currency, supersedes, status, document |
   | `pm_allocation` | commitment, act, invoice or payment; activity; optional budget line; amount or percentage |
   | `pm_variation` | commitment, number, amount, status (approved, pending, rejected), include in forecast |
   | `pm_act` | commitment, number, date, period, cumulative value, retention, advance recovery, opening flag, status, document |
   | `pm_invoice` | commitment, act, number, date, issuer, recipient, net, VAT, currency, credit note flag, opening flag, status, document |
   | `pm_payment` | commitment (nullable), date, gross, net, VAT, VAT treatment (from settlements, no VAT, reverse charge, typed rate) and typed rate, currency, advance flag, opening flag, status, document |
   | `pm_settlement` | payment, act or invoice, amount (gross) |
   | `pm_estimate` | project, activity, amount, note |
   | `pm_code_note` | project, activity, text, author, time |
   | `pm_reference_project` | name, year, building type tag, notes |
   | `pm_reference_area` | reference project, area kind, m² |
   | `pm_reference_rate` | reference project, activity, basis, rate or amount, currency, note |
   | `pm_contragent_eik` | normalised ЕИК (unique), contact. The ЕИК is validated with `party_identifiers/bg.py`; normalising removes spaces and a leading `BG` |

2. `document` columns reference `oe_documents_document` by ID only.
3. A payment's net and VAT are derived as in budget rules 6.1 and stored when the payment is confirmed. A payment whose net cannot be derived cannot be confirmed.
4. Approving a budget version stores each line's basis quantity and the project's РЗП area on the version (budget rules 6.3). Draft versions keep following the live areas.
5. Default to these tables. Reuse `contracts` only if a check shows it can hold a contract between two third parties with no events, notifications, retention ledger or finance side effects, and that its fields match. Explain the choice in the PR.

**Acceptance:**
- Migration up and down.
- Repository tests for each table.
- An activity renamed keeps its ID.
- A valid ЕИК written with and without a `BG` prefix or spaces resolves to the same contragent; an ЕИК with a wrong checksum is rejected.
- A payment without settlement or VAT treatment cannot be confirmed.
- Approving a version, then changing an area, leaves the approved version's stored quantities unchanged.
- Creating any record creates no `finance` journal entry (R2).
