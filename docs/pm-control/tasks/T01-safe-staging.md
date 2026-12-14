# T01 · Safe staging

**Phase A** · depends on: nothing · also read: nothing beyond [CORE.md](../CORE.md) · branch `pm/T01-safe-staging`

**Goal:** a staging stack that cannot affect the office deployment.

**Where:**
- `deploy/pmpm/docker-compose.yml` (lines 25–129: moving image tag, `postgres:16-alpine` at line 27, host ports 80 and 443);
- `deploy/docker/Dockerfile.unified` (HTTP health check, lines 339–342);
- `deploy/pmpm/backup.sh` and `deploy/pmpm/restore.sh`, which already back up and restore the database and the `app_data` volume together with restic, already honour `COMPOSE_PROJECT_NAME`, and are tested in `.github/workflows/pmpm-ci.yml` and `deploy/pmpm/tests/test_scripts.py`;
- `.github/workflows/pmpm-ci.yml` (images are published only from `main` today).

**Context:** the owner already runs a lab copy by hand: Compose project `pmpmlab`, app on `127.0.0.1:8081`, built locally through an uncommitted `docker-compose.override.yml`. The staging override replaces that file. Keep the same project name and port.

**Do:**
1. Add `deploy/pmpm/docker-compose.staging.yml` as an override with:
   - a pinned image digest;
   - no Caddy service;
   - the app bound to a free loopback port (default `127.0.0.1:8081`);
   - separate database and file volumes, and its own credentials (project name `pmpmlab`);
   - Postgres image `pgvector/pgvector:pg16`.
2. Disable outbound mail, connector sync and model calls in staging through environment settings. Document the variable names in `deploy/pmpm/STAGING.md`.
3. Add `scripts/pm/staging_baseline.sh`. It prints the image digest, data volumes, CAD/BIM converters, Tesseract languages, available Postgres extensions, whether a GPU is visible to Docker, startup time, memory use and active jobs.
4. **Backup and restore: extend the existing `backup.sh` and `restore.sh`; do not write new ones.** Make sure they work for the staging project, and document how in `STAGING.md`.
5. **A `lab` image.** Also publish images from `lab`, tagged `lab` and `sha-<commit>`. Staging runs the `lab` image; the office deployment keeps running `main`.
6. In `STAGING.md`, write down the production switch to the pgvector image. The owner applies it to production before T14b is deployed.

**Acceptance:**
- The merged compose config publishes no port 80 or 443 and binds only to loopback.
- Staging starts on a clean database and on a copy of an upgraded one.
- `CREATE EXTENSION vector` works on staging.
- Backup → restore gives the same document count and file hashes.
- The existing tests for `backup.sh` and `restore.sh` still pass unchanged.
