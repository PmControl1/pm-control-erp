# T10 · Recoverable job queue

**Phase C** · depends on: T09 · also read: nothing beyond [CORE.md](../CORE.md) · branch `pm/T10-job-queue`

**Goal:** a crashed or restarted worker never loses or duplicates work. Every later task runs its processing here.

**Where:**
- `backend/app/core/job_runner.py` (lines 224–272: it commits before dispatch and can fall back to in-process work);
- `backend/app/modules/bim_hub/router.py`: CAD/BIM conversion and model artefacts are dispatched through FastAPI `BackgroundTasks` (for example lines 1256, 1262, 2700 and 2846), which run in the web process and are lost on restart;
- `deploy/pmpm/docker-compose.yml`, `deploy/pmpm/backup.sh` (line 98 stops only `app`) and `deploy/pmpm/restore.sh` (line 117).

**Do:**
1. **Transactional enqueue (outbox):** the job row is written in the same transaction as the record that needs it.
2. **One worker process** (same image, shared storage), as a `worker` service in the compose file:
   - claims jobs with `SELECT … FOR UPDATE SKIP LOCKED`;
   - holds a lease with expiry and a heartbeat;
   - works outside the transaction;
   - publishes only with the current lease token.
3. **Failures:** retries with backoff; repeated failures go to a dead-letter state and a review item.
4. **Move CAD/BIM conversion onto the queue.** The conversions that PM screens trigger (model creation from a revision, model artefacts) are enqueued instead of run through `BackgroundTasks`. Leave other `BackgroundTasks` uses alone unless the PR explains why.
5. **Backup and restore stop the worker too.** Update `backup.sh` and `restore.sh` to stop and restart `worker` along with `app`, so nothing writes during a snapshot or a restore.
6. **Operation:** limit concurrency and memory. The worker's health check is its heartbeat.

**Acceptance:**
- Kill the worker during a conversion; after restart, exactly one result is published.
- A stale lease cannot publish.
- Restarting the web process during a CAD conversion does not lose it.
- The existing tests for `backup.sh` and `restore.sh` still pass, and a new test shows the worker is stopped during both.
