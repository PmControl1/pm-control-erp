# Staging: a copy that cannot affect the office

Staging runs the same stack as the office deployment, from its own folder, as
its own Compose project (`pmpmlab`), on the loopback address only. It runs the
image built from the `lab` branch, pinned by digest, on PostgreSQL with the
`vector` extension. Email, AI model calls and connector sync are switched off,
so a copy of office data cannot write to anybody or read any source.

The office keeps the `pmpm` project and the `:main` image. Nothing here is run
in the office's folder.

| | Office | Staging |
|---|---|---|
| Compose project | `pmpm` | `pmpmlab` |
| Compose files | `docker-compose.yml` | `docker-compose.yml` + `docker-compose.staging.yml` |
| Address | `https://<PMPM_DOMAIN>` through Caddy | `http://localhost:8081`, loopback only, no Caddy |
| App image | `:main` (tag, moved by `deploy.sh`) | a `lab` build, pinned by `PMPM_IMAGE_DIGEST` |
| PostgreSQL | `postgres:16-alpine` on `pmpm_pg_data` | `pgvector/pgvector:pg16` on `pmpmlab_pgvector_data` |
| Files volume | `pmpm_app_data` | `pmpmlab_app_data` |
| Backups | its own restic repository, host `pmpm` | another repository, host `pmpmlab` |

## 1. Switching staging on

In the staging folder's `deploy/pmpm/.env` (never the office's), next to the
usual settings from `.env.example`:

```ini
COMPOSE_PROJECT_NAME=pmpmlab
COMPOSE_FILE=docker-compose.yml:docker-compose.staging.yml
COMPOSE_PATH_SEPARATOR=:
# The image staging runs, by digest (section 3).
PMPM_IMAGE=ghcr.io/pmcontrol1/pm-control-erp
PMPM_IMAGE_DIGEST=sha256:<64 hex characters>
# Optional: another free loopback port than 8081.
#PMPM_STAGING_PORT=8081
# Read only as the word restore.sh asks you to type before a live restore.
# Not the office domain, so a restore here never looks like one there.
PMPM_DOMAIN=pmpmlab.localhost
```

`POSTGRES_PASSWORD` and `JWT_SECRET` are staging's own; generate them with
`openssl rand -hex 32`, never copy the office's. `docker-compose.yml` still
requires `SMTP_FROM` and `PMPM_ACME_EMAIL` to be set; staging sends no mail and
runs no Caddy, so any value does.

`COMPOSE_FILE` replaces Compose's automatic `docker-compose.override.yml`: once
it is set, an old local override in the folder is no longer read. Leave such a
file where it is; it is simply out of the way.

Before every `docker compose` command, check the project:

```powershell
docker compose config
```

Its first line must be `name: pmpmlab`. Then start it:

```powershell
docker compose up -d --wait --wait-timeout 600
```

The app answers at <http://localhost:8081> and nowhere else. The first start on
an empty database takes two to three minutes (measured: 152 s from container
start to ready, plus the image pulls); the first account to sign up becomes the
administrator, as on the office server.

### What the override does

- `name: pmpmlab`, so containers, network and volumes are staging's own, even
  if `COMPOSE_PROJECT_NAME` is forgotten.
- Caddy is in a profile (`office-only`) that nothing here names, so it is not
  started and nothing listens on 80 or 443.
- The app publishes `127.0.0.1:${PMPM_STAGING_PORT:-8081}` only.
- The app image is `${PMPM_IMAGE}@${PMPM_IMAGE_DIGEST}`. `PMPM_IMAGE_TAG` is not
  read, so a tag that moves cannot change staging; without a digest Compose
  refuses to start.
- PostgreSQL is `pgvector/pgvector:pg16` on the `pgvector_data` volume
  (section 6 explains why it never reuses `pg_data`).
- The outbound switches below are fixed in the override, not read from `.env`,
  so an `.env` copied from the office cannot turn them back on.

## 2. Outbound switches

| Variable | Staging value | Effect |
|---|---|---|
| `EMAIL_BACKEND` | `console` | Emails are written to the app log, not sent. |
| `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD` | empty | No mail server to reach even if a code path asked for SMTP. |
| `MODEL_CALLS_ENABLED` (also `OE_MODEL_CALLS_ENABLED`) | `false` | No request to an AI model provider: Anthropic, OpenAI, Gemini, every OpenAI-compatible provider and self-hosted runtime, the assistant chat, and phone-call transcription. The user sees "AI model calls are switched off on this server (MODEL_CALLS_ENABLED=false), so nothing was sent to the AI provider." |
| `CONNECTOR_SYNC_ENABLED` (also `OE_CONNECTOR_SYNC_ENABLED`) | `false` | A connector sync reads no source and imports nothing; the API answers 503 with code `connector_sync_disabled`. |

Both new switches default to `true`, so the office behaves as before. They are
checked at the point where a request would leave the stack
(`backend/app/core/outbound.py`), so saved provider keys and connector sources
in a copied database stay unused.

Not switched off by this override, and worth knowing before a copy of office
data goes in:

- Chat integrations (Slack, Microsoft Teams, Discord, Telegram, WhatsApp) and
  notification webhooks post to the addresses saved in the database. On a copy
  of office data, remove or disable them in the app before triggering events.
- Single sign-on (OIDC) talks to the provider saved in the settings.
- Lookups that send no project data: weather, geocoding, exchange rates,
  release and update checks, catalogue and cost database downloads, language
  pack and embedding model downloads.

## 3. The image staging runs

CI publishes the image from `lab` as `:lab` and `:sha-<commit>`, after the same
checks that guard `:main`. The run summary of the `Docker image` job prints the
`PMPM_IMAGE_DIGEST=` line to paste. To read the digest of a tag yourself:

```powershell
docker pull ghcr.io/pmcontrol1/pm-control-erp:sha-<commit>
docker image inspect --format "{{index .RepoDigests 0}}" ghcr.io/pmcontrol1/pm-control-erp:sha-<commit>
```

The part after `@` is the digest. A locally built image works the same way:
`docker build ... -t pmpm-lab:<name>` from the repository root, then
`PMPM_IMAGE=pmpm-lab` and the digest `docker image inspect` prints for it.

To update staging, change `PMPM_IMAGE_DIGEST`, check `docker compose config`,
then `docker compose up -d --wait --wait-timeout 600 app`. To go back, put the
previous digest back. `deploy.sh` is for the office only: it moves
`PMPM_IMAGE_TAG`, which staging does not read.

## 4. Baseline

`scripts/pm/staging_baseline.sh` prints what a staging stack actually is: the
image and its digest and revision, the data volumes and their size, the CAD/BIM
converters found in the image, the Tesseract languages, the PostgreSQL
extensions available and installed (`vector` among them), whether Docker sees
a GPU, the last startup time, memory use and the jobs that are still queued or
running. It changes nothing. From the repository root, in a bash shell (WSL on
Windows):

```bash
bash scripts/pm/staging_baseline.sh
bash scripts/pm/staging_baseline.sh --fingerprint   # also counts documents and hashes every file
```

The fingerprint is a document count, a digest over every document's id and
content hash, and a file count and digest over the files volume. Two runs that
print the same fingerprint hold the same documents and the same files.

## 5. Backups and restores on staging

`backup.sh` and `restore.sh` read the same `.env` as Compose, so in the staging
folder they act on `pmpmlab`: its database, its `pmpmlab_app_data` volume and
restic host `pmpmlab`. Give staging a backup repository of its own:

```ini
# An absolute local path is fine for staging: it is mounted into the restic
# container at the same path. A bucket works too, under its own prefix.
RESTIC_REPOSITORY=/home/<you>/pmpmlab-backup/restic
RESTIC_PASSWORD=<openssl rand -base64 32, kept in a password manager>
# Where the dump is written before upload, and where a restore unpacks;
# the defaults under /var need root.
BACKUP_STAGING=/home/<you>/pmpmlab-backup/staging
RESTORE_TMPDIR=/home/<you>/pmpmlab-backup/tmp
```

Never point staging at the office's repository: `forget --prune` and `check`
take exclusive locks, so a staging run could hold up the office's nightly
backup. The scripts refuse to run when:

- Compose would act on another project than `COMPOSE_PROJECT_NAME` names;
- the staging override is on while the project is `pmpm`;
- the repository already holds snapshots from host `pmpm`.

Run them in a bash shell (WSL on Windows) from `deploy/pmpm`:

```bash
./backup.sh
./restore.sh --list
./restore.sh --test          # restores into a throwaway database, on the stack's own PostgreSQL image
./restore.sh <ID>            # replaces staging's database and files; asks for PMPM_DOMAIN
```

To prove a round trip, print the fingerprint (section 4), back up, restore,
and print it again: the document count and the two digests must be the same.

`restore.sh` reads only the snapshots of its own host, so an office snapshot
(host `pmpm`) does not restore into staging as it is. Bringing office data into
staging is a separate decision; if it is made, remove the chat integrations
and webhooks the copy brings along (section 2) before using it.

## 6. Moving PostgreSQL to pgvector

`postgres:16-alpine` initialized its data directory with collation
`en_US.utf8` under musl. `pgvector/pgvector:pg16` is Debian, and glibc sorts
`en_US.utf8` differently, so pointing it at the old directory would leave every
text index silently out of order. The data therefore moves by dump and restore,
which rebuilds every index, onto a new volume. The old volume is kept until the
new database has proven itself.

### A staging folder that ran the old setup

1. With the old `.env`: `./backup.sh`, and note the snapshot ID.
2. Switch `.env` to staging (section 1), check `docker compose config`, and
   `docker compose up -d --wait --wait-timeout 600`: the app starts on a new,
   empty database on `pgvector_data`.
3. `./restore.sh --test <ID>`, then `./restore.sh <ID>`.
4. Compare `staging_baseline.sh --fingerprint` before step 1 and after step 3.

The old `<project>_pg_data` volume stays, unused; delete it by hand only when
you no longer want to go back.

### Production (the owner applies this before T14b)

In the office deployment's folder, with the office's `.env`:

1. Make sure the folder has this change's `backup.sh` and `restore.sh`: from it
   on, `restore.sh --test` uses the stack's own PostgreSQL image.
2. `docker compose config`: the first line must be `name: pmpm`.
3. Announce the downtime, then stop the proxy so nobody writes during the move:
   `docker compose stop caddy`.
4. `./backup.sh`, then `./restore.sh --test`, and write down the snapshot ID
   and the counts it prints.
5. `docker compose stop app`.
6. In `docker-compose.yml`, change the `postgres` service's image to
   `pgvector/pgvector:pg16` and its volume line to
   `- pgvector_data:/var/lib/postgresql/data`, and add `pgvector_data:` under
   the top-level `volumes:`. Keep `pg_data:` there too, so the old volume
   stays known to Compose.
7. `docker compose config` again (`name: pmpm`), then start only the new,
   empty database: `docker compose up -d --no-deps --wait postgres`.
8. `./restore.sh <ID>` with the ID from step 4 and the office domain when it
   asks. It restores the database and files and starts the app, and keeps the
   old copies until the app reports healthy.
9. Compare the counts it prints with step 4, then check the extension is there:
   `docker compose exec postgres psql -U oe -d openestimate -c "select name, default_version from pg_available_extensions where name = 'vector'"`.
10. `docker compose up -d caddy`, and sign in.

Do not delete `pmpm_pg_data`. To go back: `docker compose stop app`, undo the
two lines of step 6, `docker compose up -d postgres app`. Anything entered after
step 3 is then not there; restore a later backup with the old image if needed.

The same two lines then go into `docker-compose.yml` on `main`. Merge that only
once the office has been moved: `deploy.sh` with the new file on an office that
was not moved would start PostgreSQL on an empty volume.
