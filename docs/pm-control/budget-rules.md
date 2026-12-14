# PM Control build plan · Budget calculation rules

Plan v2.2 · read with [CORE.md](CORE.md)

These rules are normative. T05 implements them; T02, T04a, T06a, T06b, T07, T13, T18a, T20 and T22 use them. Section numbers (6.1–6.4) are kept from earlier plan versions, so references such as "case 17" or "6.3" stay valid.

## 6.1 Conventions

- **All amounts are net of VAT.** VAT is stored on invoices and payments and shown separately.
- **Payments are recorded gross.** The gross amount (what left the bank) is the authoritative figure, because a Bulgarian payment order (платежно нареждане) carries only that. Net and VAT are derived:
  - from the invoices the payment settles, in proportion to each invoice's net and gross; or
  - from an explicit VAT treatment on the payment: no VAT, reverse charge, or a VAT rate the user types.

  Never assume a VAT rate. A payment whose net cannot be derived stays `draft` and goes to review; it counts nowhere until confirmed.
- **Amounts are `Decimal`.** A payment's derived net is rounded half-up to 2 decimals when stored, and its VAT is gross − net, so net + VAT always equals gross. Every other figure is rounded half-up to 2 decimals only for display and export.
- **Currency.** Each project has a currency (EUR by default). BGN records convert at the fixed rate 1.95583 through `backend/app/core/euro_conversion.py` (lines 89–150).
- **Status.** Only records with status `confirmed` count. `draft` and `void` records are ignored.
- In the acceptance cases (6.4), payment amounts are net unless a case says gross; their VAT treatment is explicit.

## 6.2 Per commitment

A commitment `k` is a contract, an award not yet replaced by a contract, or a direct cost. Payments with no contract are grouped into one direct commitment per (contragent, activity). An award replaced by a contract (`supersedes`) is ignored.

Each contract or award has a **certification mode**:
- `acts`: work is certified by Акт 19 protocols (the default for СМР contracts);
- `invoices`: work is certified by invoices (for example design or supply contracts).

| Quantity | Rule |
| --- | --- |
| Value `V` | Contract (or award) value + approved variations |
| Pending `Vp` | Pending variations marked "include in forecast" |
| Certified `C` | **Mode `acts`:** the latest confirmed cumulative act value. An invoice linked to an act never adds. An invoice linked to no act is flagged for review and does not count. **Mode `invoices`:** the sum of its invoices, credit notes negative. An act recorded on it is flagged for review and does not count. **Direct commitment:** `C = P` |
| Invoiced `I` | Sum of invoices (information only) |
| Paid `P` | Sum of payments (net), including advances |
| Retention `Rt` | Retention held on the latest act, if recorded (information; part of unpaid) |
| Unpaid | `max(C − P, 0)` |
| Advance outstanding | `max(P − C, 0)` |
| Forecast `F` | `max(V + Vp, C)` for contracts and awards; `C` for a direct commitment |
| Remaining work | `F − C` |
| Cash still to pay | `max(F − P, 0)`. If `P > F`, flag "overpaid" |

**Opening position** of a running contract, as of a date: certified, paid, and optionally the retention held.
- Mode `acts`: it creates an opening act (cumulative value = certified, with the retention) and an opening payment.
- Mode `invoices`: it creates an opening invoice (= certified) and an opening payment.
- An outstanding advance follows from paid > certified; there is no separate field.
- The engine treats opening records like any others (cases 17, 23, 24).

## 6.3 Per activity and per project

- A commitment's amounts are split across activities by its allocations (amounts or percentages that sum to its value). Acts, invoices and payments follow the commitment's allocation unless they carry their own.
- Activity totals are sums over commitments:
  - **Committed** = sum of `V` over contracts and awards.
  - **Certified, invoiced and paid** are the sums of the amounts allocated to the activity.
  - **Unpaid, advance outstanding and retention** are computed per commitment first (6.2), then distributed to its activities: unpaid and retention in proportion to each activity's share of the commitment's certified amount; advance outstanding in proportion to each activity's share of the commitment's paid amount. Activity figures therefore always add up to the commitment's, and nothing nets across commitments (R14). *This distribution is the default pending the director's confirmation (open decision D1 in [BUILD_PLAN.md](BUILD_PLAN.md)); implement it behind one function so it can change in one place.*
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
- A basis made of area entries recalculates when those areas change, **in draft versions only**. Approving a version stores each line's basis quantity with it, so later area changes never alter an approved version. "Recalculate from current areas" on an approved version creates a new draft.
- Rate per unit is shown per line. It is shown per activity only when all its lines share one basis.
- Per m² РЗП = amount ÷ the project's РЗП area. An approved version uses the РЗП area stored at approval.
- Contingency is its own line: a percentage of the sum of the other lines.

**Actual rates** of a project, for reuse and comparison:

- Per activity: forecast at completion ÷ basis quantity, and per m² РЗП.
- Per line: only when every allocation of that activity names a budget line.
- The rate is labelled **final** when the project is marked complete, and **forecast** otherwise.

**Cash flow per month:**

- Actual = payments in that month.
- Planned = unpaid acts in their due month (act date + payment term, default 30 days), plus the rest of the cash still to pay, spread evenly to the project's end date or over months the user sets.
- The portfolio view sums the projects the user may see with financials.

## 6.4 Acceptance cases (synthetic numbers; amounts in EUR)

| # | Setup | Expected |
| --- | --- | --- |
| 1 | Activity A1 budget 100,000. Contract K1 80,000 on A1. Acts cumulative 30,000 then 50,000; invoices 30,000 (act 1) and 20,000 (act 2); payment 40,000. Estimate 5,000 for uncontracted A1 work | Certified 50,000 (not 100,000), invoiced 50,000, paid 40,000, unpaid 10,000, forecast 85,000, remaining 35,000, saving 15,000, cash still to pay 45,000 |
| 2 | Activity A2 budget 120,000. Contract K2 100,000; advance paid 20,000; no acts | Certified 0, advance 20,000, unpaid 0, forecast 100,000 (not 120,000), saving 20,000, cash still to pay 80,000 |
| 3 | Case 2, then an act cumulative 30,000 with advance recovery 6,000, paid 24,000 | Certified 30,000, paid 44,000, advance 14,000, unpaid 0, forecast 100,000 |
| 4 | Activity A3: contractor X certified 50,000, paid 40,000; contractor Y certified 40,000, paid 50,000 | Unpaid 10,000 and advance 10,000 (not 0 and 0) |
| 5 | Award 90,000 on A4, then contract 85,000 that supersedes it | Committed 85,000 (not 175,000) |
| 6 | Contract 10,000 on A5 in mode `invoices`; invoice 10,000, credit note −2,000 | Certified 8,000, forecast 10,000, remaining 2,000 |
| 7 | Contract 50,000; approved variation 6,000; pending variation 4,000 | Forecast 56,000; with the pending variation marked "include", 60,000 |
| 8 | Contract 20,000; cumulative act 23,000 | Forecast 23,000, remaining 0 |
| 9 | Direct payment 3,000 to a contragent on A6, no contract | Certified 3,000, paid 3,000, forecast 3,000 |
| 10 | Payment 4,000 with no commitment and no activity | In the unallocated row; in project paid; in no activity |
| 11 | Parent with children: variance +15,000 and −5,000 | Parent variance +10,000; drawer lists the 5,000 overrun |
| 12 | Areas: offices 9,000 m², garage 2,000 m², РЗП 12,500 m². Activity with two lines: offices at 60/m², garage at 40/m² | 540,000 + 80,000 = 620,000; per m² РЗП 49.60; no single per-unit rate shown for the activity |
| 13 | Case 12 in a draft version, garage area changed to 2,200 m² (the РЗП entry stays 12,500) | Garage line 88,000; total 628,000; per m² РЗП 50.24 |
| 14 | New project (offices 6,000, garage 1,500, РЗП 8,000) budgeted from case 12's rates; offices rate overridden to 65 with a note | 390,000 + 60,000 = 450,000; note kept; source rate 60 shown beside 65 |
| 15 | Contingency 7% on lines totalling 620,000 | Contingency line 43,400; budget 663,400 |
| 16 | Payment 19,558.30 BGN | 10,000.00 EUR |
| 17 | Contract 200,000 (mode `acts`) with opening position certified 120,000, paid 100,000; later act cumulative 150,000 | Unpaid 20,000; after the act, certified 150,000 (not 270,000), unpaid 50,000 |
| 18 | Act cumulative 50,000 with retention 2,500; payments 47,500 | Unpaid 2,500, shown as "of which retention 2,500" |
| 19 | Any case | Zero `finance` journal entries created (R2) |
| 20 | Contract K 100,000 allocated 60% to A1 and 40% to A2. Act cumulative 50,000 allocated entirely to A1. Advance payment 40,000 following the contract allocation (24,000 A1, 16,000 A2) | Commitment: certified 50,000, paid 40,000, unpaid 10,000, advance 0. A1: certified 50,000, paid 24,000, unpaid 10,000, advance 0. A2: certified 0, paid 16,000, unpaid 0, advance 0. Activity totals unpaid 10,000 and advance 0 (not 26,000 and 16,000) |
| 21 | Invoice net 10,000, VAT 2,000. Payment of 6,000 gross that settles it | Paid net 5,000, VAT 1,000 |
| 22 | Direct payment of 5,000 gross: (a) with VAT treatment "no VAT"; (b) with no settlement and no VAT treatment | (a) paid net 5,000, VAT 0; (b) held in review as `draft`, counted nowhere |
| 23 | Supply contract 40,000 in mode `invoices`; opening position certified 30,000, paid 30,000; later invoice 10,000 | Certified 40,000, unpaid 10,000, remaining 0; no review flag |
| 24 | Contract 200,000 (mode `acts`); opening position certified 120,000, paid 100,000, retention held 6,000 | Unpaid 20,000, shown as "of which retention 6,000" |
| 25 | Case 12 as an approved version, then garage area changed to 2,200 m² | The approved version stays 620,000 and 49.60 per m² РЗП. "Recalculate from current areas" creates a draft with 628,000 and 50.24 |
