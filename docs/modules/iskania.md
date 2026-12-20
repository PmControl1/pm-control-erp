# Payment requests (искания за плащане)

An engineer picks a configured project, uploads the signed scans, checks the
suggested values beside the originals and confirms. The module returns one PDF
(a Bulgarian cover plus every original page it uses) and a filled copy of the
project's register workbook. Nothing is issued without a person confirming it,
and the module never initiates a payment or copies a signature onto a cover.

Backend: `backend/app/modules/iskania/`, mounted at `/api/v1/iskania`.
Frontend: `frontend/src/modules/iskania/`, route `/iskania`, sidebar row in the
commercial group beside contracts and at the head of the core menu's commercial
section (`frontend/src/app/layout/workspaces.ts`). The menu row is on by
default; the server settings below decide whether anything can be read or
issued, and the screen says which one is off. Tests:
`backend/tests/modules/iskania/` and the `*.test.ts` files beside the frontend
module.

## Setup

1. **Server settings.** In `deploy/pmpm/.env` (see `.env.example`):

   | Setting | Default | Meaning |
   |---|---|---|
   | `OE_ISKANIA_ENABLED` | `false` | Switches the module on. |
   | `OE_ISKANIA_ANTHROPIC_API_KEY` | empty | This module's own server-side key. No user enters a key, and no other feature reads this one. Empty means uploads go to manual entry. |
   | `OE_ISKANIA_MODEL` | `claude-opus-5-5` | The exact model id. The module never falls back to another model or provider. |
   | `OE_ISKANIA_ALLOW_EXTERNAL_PROCESSING` | `false` | Whether real uploaded pages may be sent for reading. Separate from the switch above. |
   | `OE_ISKANIA_REGISTER_MODE` | `copy` | `copy` fills a private copy of each register; `live` is for after the register owner approves publication. |

   Optional limits: `OE_ISKANIA_MAX_FILES` (20), `OE_ISKANIA_MAX_PAGES` (150),
   `OE_ISKANIA_MAX_FILE_MB` (40), `OE_ISKANIA_MAX_CONCURRENT_BATCHES` (1),
   `OE_ISKANIA_REQUEST_TIMEOUT_S` (240).

   Then `./deploy.sh` (or restart the app container). The tables are created on
   boot; `alembic upgrade head` brings an existing database to revision
   `v203_iskania_payment_requests`.

2. **Test the key with a synthetic page.** As an administrator open
   *Payment requests → Project settings* and press *Test with a synthetic page*.
   Only a page the server draws itself is sent, so this works while
   `OE_ISKANIA_ALLOW_EXTERNAL_PROCESSING` is still `false`.

3. **Before real scans are read**, confirm that the company permits this route
   for these documents. The provider's direct API offers global and US
   inference, not an EU-only option. If EU-only handling is required, leave
   external processing off: uploads then go straight to manual review, and
   review, issuing and downloads all still work. The full workbook never leaves
   the application, and operational logs carry no page images, raw model
   answers or bank details.

4. **Configure a project once** (administrator, *Project settings*):
   - parties, approved client legal names and ЕИК, subprojects, requesters and
     the names and titles printed for approval;
   - budget articles (the reading can only propose one from this list),
     payment types exactly as the register writes them, optional supplier
     defaults;
   - the cover title and an optional logo or project photo;
   - a **test copy** of the register workbook, its worksheet, header row,
     header check, supported rows, the column for each value, and the formula
     columns that are never written;
   - numbering: test numbers in copy mode; later, ERP-reserved or registrar
     numbers.

   `docs/modules/iskania-sample-profile.json` shows every field with invented
   values. Its register mapping follows the initial column rule and leaves the
   work-amount column unmapped on purpose: on the sampled layout the work
   column is a formula fed from a currency-conversion column, so which input
   column takes the amount has to be checked on the real template first.

5. **Check a sample, then enable.** *Generate a sample cover and register
   copy*, open the cover, open the register copy in desktop Excel and compare
   its calculated totals with the sample payable shown on screen. Record the
   check (the two boxes are separate: the Excel comparison and the column
   mapping), then *Enable for engineers*. Every later save creates a new
   version that has to be checked again; until the mapping is verified, the
   register export of that project stays blocked while PDFs and drafts work.

## How a request is made

1. Upload PDFs for one project, in any order. Originals are stored as uploaded,
   with their fingerprints, page counts and order. Encrypted or unreadable
   files are refused with the reason; the same set uploaded twice opens the
   earlier upload instead of creating a second one.
2. Processing runs in the app process, at most
   `OE_ISKANIA_MAX_CONCURRENT_BATCHES` at a time, with its state in PostgreSQL.
   Each stage is stored as it finishes (render, reading A, grouping, reading B,
   requests), so a restart resumes where it stopped and never repeats a stored
   reading. Transient failures are retried; a failed upload says why and can
   be retried from the screen.
3. Reading A classifies every page and reads numbers, parties, dates and the
   printed totals. Pages are grouped into one request per invoice by explicit
   references, continuations, or supplier and period and amount together.
   Every page ends up included, held aside or excluded, always with a reason.
4. Reading B reads the money of each proposed request again from the grouped
   pages alone, without reading A's answers or an earlier cover.
5. The totals are always calculated, in Decimal, with unknown kept apart from
   zero: tax base = work after discounts − applied advance; VAT 20 %; payable =
   invoice gross − confirmed retention ± bonuses and penalties. A printed total
   that disagrees, two readings that disagree, an unknown amount, a client
   outside the profile, another currency or VAT treatment, a credit note or
   grouped invoices all block issuance until resolved.
6. *Confirm and generate* freezes the request, gives it a number (a test number
   in copy mode), renders the cover, merges the original pages, checks the
   packet against its manifest, and writes the register row into a new
   revision of the project's register copy. Each output has its own state and
   its own retry; a failed register write is retried without a new reading or
   a second number. Confirming again never creates a second record.
7. When the new cover must be signed: *Print the first page only*, sign it,
   *Attach the signed request*. The page is compared with the request (number,
   invoice, amount, currency and the version code printed on it), the engineer
   confirms the match, and a new PDF version replaces only the cover. A signed
   page for an earlier version is refused.

## Data

| Table | Holds |
|---|---|
| `oe_iskania_profile` | Versioned project configuration, template and logo references, verification. |
| `oe_iskania_batch` | One upload: files, pages and their states, both readings, grouping, usage, status. |
| `oe_iskania_request` | One request: fields with source and state, disagreements, corrections, pages, frozen record, outputs, signed covers. |
| `oe_iskania_number_series` | Next number per project and series, reserved with `SELECT … FOR UPDATE`. |
| `oe_iskania_register_revision` | Every revision of a project's register copy, the rows it holds and the template it came from. |

Files live in the private storage backend under `iskania/<project>/…`.
Every route checks project access (404 for both missing and not yours) on top
of its permission: `finance.read` / `finance.create` / `finance.update`,
`iskania.issue` (EDITOR) to confirm and `iskania.publish` (MANAGER) reserved
for live publication; project settings are administrator-only.

## What is not switched on yet

- **Live publication** to the official register. `OE_ISKANIA_REGISTER_MODE=live`
  marks publication as an output, and it reports *publisher not configured*
  until a publisher for the register's location is added and the register
  owner has approved the process; downloads keep working.
- **Real-case regression set.** The tests use invented documents only. The
  historical packets for the release test (and the cases named in the build
  brief) stay in approved private storage, outside this repository.

## Rollback

The module is additive: five new tables, one new route prefix, one opt-in
frontend module, five new settings. Nothing existing reads its tables.

1. **Stop new work:** set `OE_ISKANIA_ENABLED=false` and restart. Uploads and
   confirmations are refused; issued requests and their files stay
   downloadable. In copy mode the official register was never touched, so
   there is nothing to undo there.
2. **Stop real documents leaving the server** without stopping the module:
   `OE_ISKANIA_ALLOW_EXTERNAL_PROCESSING=false`. New uploads go to manual entry.
3. **Remove the code:** deploy the previous image tag (`PMPM_IMAGE_TAG=sha-…`).
   The tables stay and are ignored. To drop them as well, take a backup first
   (`backup.sh`), then `alembic downgrade v202_boq_import_recipes`, and remove
   the `iskania/` prefix from the storage volume if the files are no longer
   needed.
