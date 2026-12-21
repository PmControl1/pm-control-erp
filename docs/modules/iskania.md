# Payment requests (искания за плащане)

An engineer picks any project they can open, drops in the documents (PDFs or
photos of the pages, or pastes them), checks what was read on one screen and
presses *Generate the PDF*. The module returns one PDF: a Bulgarian cover
followed by every original page it uses. Nothing has to be set up per project
first. Nothing is issued without a person pressing *Generate*, and the module
never initiates a payment or copies a signature onto a cover.

Backend: `backend/app/modules/iskania/`, mounted at `/api/v1/iskania`.
Frontend: `frontend/src/modules/iskania/`, route `/iskania`, sidebar row in the
commercial group beside contracts and at the head of the core menu's commercial
section (`frontend/src/app/layout/workspaces.ts`). The menu row is on by
default; the server settings below decide whether anything can be read or
issued, and the screen says which one is off. Tests:
`backend/tests/modules/iskania/` and the `*.test.ts` files beside the frontend
module.

## Setup

Only the server settings. In `deploy/pmpm/.env` (see `.env.example`):

| Setting | Default | Meaning |
|---|---|---|
| `OE_ISKANIA_ENABLED` | `false` | Switches the module on. |
| `OE_ISKANIA_ANTHROPIC_API_KEY` | empty | This module's own server-side key. No user enters a key, and no other feature reads this one. Empty means uploads go to manual entry. |
| `OE_ISKANIA_MODEL` | `claude-opus-5-5` | The exact model id. The module never falls back to another model or provider. |
| `OE_ISKANIA_ALLOW_EXTERNAL_PROCESSING` | `false` | Whether real uploaded pages may be sent for reading. Separate from the switch above. |

Optional limits: `OE_ISKANIA_MAX_FILES` (20), `OE_ISKANIA_MAX_PAGES` (150),
`OE_ISKANIA_MAX_FILE_MB` (40), `OE_ISKANIA_MAX_CONCURRENT_BATCHES` (1),
`OE_ISKANIA_REQUEST_TIMEOUT_S` (240).

Then restart the app container. The tables are created on boot; `alembic
upgrade head` brings an existing database to revision
`v203_iskania_payment_requests`.

`POST /api/v1/iskania/self-test` (administrators) reads one page the server
draws itself, which checks the key while
`OE_ISKANIA_ALLOW_EXTERNAL_PROCESSING` is still `false`. The provider's direct
API offers global and US inference, not an EU-only option; with external
processing off, uploads go straight to manual entry and everything else still
works. Operational logs carry no page images, raw model answers or bank
details.

## How a request is made

1. Pick the project and drop the documents for it, in any order: PDFs, photos
   or scans of pages (JPEG, PNG, WebP, TIFF, BMP, GIF), dragged in, chosen or
   pasted with Ctrl+V. A photo becomes a one-page PDF of about A4 size on
   arrival, turned the way the camera held it. PDFs are stored as uploaded,
   with their fingerprints, page counts and order. Encrypted or unreadable
   files and anything that is neither a PDF nor a picture are refused with the
   reason; the same set uploaded twice opens the earlier upload instead of
   creating a second one.
2. Processing runs in the app process, at most
   `OE_ISKANIA_MAX_CONCURRENT_BATCHES` at a time, with its state in PostgreSQL.
   Each stage is stored as it finishes (render, reading A, grouping, reading B,
   requests), so a restart resumes where it stopped and never repeats a stored
   reading. Transient failures are retried; a failed upload says why and can
   be retried from the screen.
3. Reading A classifies every page and reads numbers, parties, dates and the
   printed totals. Pages are grouped into one request per invoice by explicit
   references, continuations, or supplier and period and amount together.
   An upload with exactly one invoice is one request: every other page joins
   it, recognised or not, except a second copy of a page or the cover of
   another request. A page uploaded on its own (a photo) continues the
   document uploaded just before it, so a two-page protocol photographed page
   by page stays one document. Every page ends up included, held aside or
   excluded, always with a reason. An upload that becomes one request with
   every page in it opens that request's review straight away.
4. Reading B reads the money of each proposed request again from the grouped
   pages alone, without reading A's answers or an earlier cover.
5. The review screen shows the pages beside the values, each value with the
   page it was read from. The totals are always calculated, in Decimal, with
   unknown kept apart from zero: tax base = work after discounts − applied
   advance; VAT 20 %; payable = invoice gross − confirmed retention ± bonuses
   and penalties. What holds a request up: a supplier, ЕИК, invoice number or
   date that is missing; a printed total or the two readings disagreeing; an
   unknown amount; a page that is not accounted for. What the second reading
   noticed in words (an invoice citing a protocol that is not attached), and
   pages that joined only because the upload had one invoice, are shown to
   look at and never hold "Generate" up. Another currency, another
   VAT treatment, a credit note or several invoices in one request are shown
   to look at closely and accepted with a note. The requester is the person
   who uploaded; budget article and payment type are printed when known and
   never required.
6. *Generate the PDF* freezes the request, gives it the project's next number
   (1, 2, 3 …), renders the cover, merges the original pages and checks the
   packet against its manifest. A failed PDF is made again without a new
   reading or a second number. Generating again never creates a second
   record; a request reopened for correction keeps its number.
7. When the cover must be signed: *Print the first page only*, sign it,
   *Attach the signed request*. The page is compared with the request (number,
   invoice, amount, currency and the version code printed on it), the engineer
   confirms the match, and a new PDF version replaces only the cover. A signed
   page for an earlier version is refused.

## Data

| Table | Holds |
|---|---|
| `oe_iskania_profile` | Per-project configuration, stored with the defaults on first use. Older rows may hold the first version's register layout, which is ignored. |
| `oe_iskania_batch` | One upload: files, pages and their states, both readings, grouping, usage, status. |
| `oe_iskania_request` | One request: fields with source and state, disagreements, corrections, pages, frozen record, outputs, signed covers. |
| `oe_iskania_number_series` | Next number per project and series, reserved with `SELECT … FOR UPDATE`. |
| `oe_iskania_register_revision` | Register copies made by the first version. Nothing writes it now. |

Files live in the private storage backend under `iskania/<project>/…`.
Every route checks project access (404 for both missing and not yours) on top
of its permission: `finance.read` / `finance.create` / `finance.update`, and
`iskania.issue` (EDITOR) to generate.

## Parked

- **Filling the firm's Excel register.** The first version filled a copy of
  each project's register workbook after an administrator mapped its columns
  by hand; that setup was more work than filling the register by hand, so it
  was taken out. It comes back once the columns can be worked out from the
  workbook itself.
- **Real-case regression set.** The tests use invented documents only. The
  historical packets for the release test stay in approved private storage,
  outside this repository.

## Rollback

The module is additive: five tables, one route prefix, one frontend module,
four settings. Nothing existing reads its tables.

1. **Stop new work:** set `OE_ISKANIA_ENABLED=false` and restart. Uploads and
   generation are refused; issued requests and their files stay downloadable.
2. **Stop real documents leaving the server** without stopping the module:
   `OE_ISKANIA_ALLOW_EXTERNAL_PROCESSING=false`. New uploads go to manual entry.
3. **Remove the code:** deploy the previous image tag (`PMPM_IMAGE_TAG=sha-…`).
   The tables stay and are ignored. To drop them as well, take a backup first
   (`backup.sh`), then `alembic downgrade v202_boq_import_recipes`, and remove
   the `iskania/` prefix from the storage volume if the files are no longer
   needed.
