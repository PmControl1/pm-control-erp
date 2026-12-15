#!/usr/bin/env bash
# Restore from the off-server backups that backup.sh makes.
#
#   ./restore.sh --list           show the snapshots there are
#   ./restore.sh --test [ID]      prove a snapshot restores, WITHOUT touching
#                                 the live platform: the database goes into a
#                                 throwaway PostgreSQL and its counts are shown
#                                 beside the live ones for manual comparison
#   ./restore.sh [ID]             replace the live database and files with the
#                                 snapshot (asks you to type the domain first)
#
# ID defaults to the newest snapshot. The snapshot is unpacked under
# RESTORE_TMPDIR (default /var/tmp); --test unpacks only the database.
#
# A live restore can be undone until it has proven itself (AUD-019): every
# image it needs is pulled before anything changes, the live database is
# renamed aside rather than dropped, the files are swapped inside their volume
# with the old ones kept beside them, and the app has to report healthy on the
# restored data. If any step fails, the old database and files are put back
# and the app is started on them again. Only after a healthy start are the
# old copies removed.
set -euo pipefail
# The absolute path of this script, so the lock below can run it again
# after the cd: `bash deploy/pmpm/restore.sh` from elsewhere used to re-run
# a relative path that no longer existed and exit 127 (AUD-068).
script="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/$(basename -- "${BASH_SOURCE[0]}")"
cd "$(dirname "$script")"
umask 077
# A deploy calls backup.sh while holding this same lock. Inherit that ownership
# rather than opening a second lock and deadlocking. Manual/timer runs serialize.
if [ "${PMPM_MAINTENANCE_LOCKED:-}" != "$PWD" ]; then
  PMPM_MAINTENANCE_LOCKED="$PWD" flock -n -E 75 "$PWD/.maintenance.lock" bash "$script" "$@" && exit 0
  status=$?
  [ "$status" -ne 75 ] || echo "Another backup, restore or deployment is running." >&2
  exit "$status"
fi
set -a; . ./.env; set +a
# The Compose project. docker-compose.yml names it pmpm; COMPOSE_PROJECT_NAME
# in .env overrides that for Compose, and the volumes and snapshots here follow
# it, so a second instance on the same server (a staging copy) backs up and
# restores its own data instead of the first one's (AUD-069).
PROJECT="${COMPOSE_PROJECT_NAME:-pmpm}"
[[ "$PROJECT" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || { echo "COMPOSE_PROJECT_NAME must be lower-case letters, digits, - and _." >&2; exit 1; }

: "${RESTIC_REPOSITORY:?Set RESTIC_REPOSITORY in .env}"
: "${RESTIC_PASSWORD:?Set RESTIC_PASSWORD in .env}"

# Compose has to act on this same project; backup.sh explains why.
compose_config="$(docker compose config)" || { echo "docker compose config failed; fix .env first." >&2; exit 1; }
compose_project="$(sed -n '1s/^name: //p' <<<"$compose_config")"
if [ -n "$compose_project" ] && [ "$compose_project" != "$PROJECT" ]; then
  echo "Compose acts on project $compose_project but COMPOSE_PROJECT_NAME says $PROJECT. Set COMPOSE_PROJECT_NAME=$compose_project in .env." >&2
  exit 1
fi
if [ "$PROJECT" = pmpm ] && [[ "${COMPOSE_FILE:-}" == *staging* ]]; then
  echo "The staging override is on, but the project is pmpm, the office deployment's. Set COMPOSE_PROJECT_NAME=pmpmlab in .env." >&2
  exit 1
fi

RESTIC_IMAGE="restic/restic:0.18.0"
# The throwaway PostgreSQL that proves a snapshot restores runs the stack's own
# image: a dump of a pgvector database (staging, and the office once it moves,
# STAGING.md) creates the vector extension, which postgres:16-alpine lacks.
PG_IMAGE="$(docker compose config --images postgres 2> /dev/null | head -n 1 || true)"
PG_IMAGE="${PG_IMAGE:-postgres:16-alpine}"
# Pinned: a floating tag can change under a restore that is half done.
HELPER_IMAGE="alpine:3.22"
FILES_VOLUME="${PROJECT}_app_data"
LIVE_DB="openestimate"
# A repository on this server's own disk, named by an absolute path (a staging
# copy's, say), is mounted into the restic container at that same path.
repository_mount=()
case "$RESTIC_REPOSITORY" in
  /*) repository_mount=(-v "$RESTIC_REPOSITORY:$RESTIC_REPOSITORY") ;;
esac

mode="live"
case "${1:-}" in
  --list) mode="list"; shift ;;
  --test) mode="test"; shift ;;
esac
snapshot="${1:-latest}"
if [ "$mode" = live ]; then
  : "${PMPM_DOMAIN:?Set PMPM_DOMAIN in .env before a live restore}"
fi

# No -i: restic reads nothing from stdin here, and an attached stdin swallowed
# whatever was piped into this script, the typed confirmation included (AUD-067).
restic() {
  docker run --rm \
    -e RESTIC_REPOSITORY -e RESTIC_PASSWORD -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY \
    -v "${PROJECT}_restic_cache":/root/.cache/restic \
    ${repository_mount[@]+"${repository_mount[@]}"} \
    ${RESTORE_TARGET:+-v "$RESTORE_TARGET":/restore} \
    "$RESTIC_IMAGE" "$@"
}
helper() {
  docker run --rm "$@"
}

if [ "$mode" = "list" ]; then
  restic snapshots --host "$PROJECT"
  exit 0
fi

# Every image the run needs, before anything changes: a registry outage or a
# rate limit then stops the restore while the live platform is untouched.
for image in "$RESTIC_IMAGE" "$PG_IMAGE" "$HELPER_IMAGE"; do
  docker pull -q "$image" > /dev/null || { echo "Could not pull $image; nothing was changed." >&2; exit 1; }
done

tmp_root="${RESTORE_TMPDIR:-/var/tmp}"
if [ "$mode" = live ]; then
  # A full restore unpacks every file of the snapshot here first.
  need="$(restic stats "$snapshot" --host "$PROJECT" --mode restore-size --json 2> /dev/null \
    | sed -n 's/.*"total_size":[[:space:]]*\([0-9][0-9]*\).*/\1/p' | head -n 1 || true)"
  free="$(df -Pk "$tmp_root" | awk 'NR == 2 { print $4 * 1024 }')"
  if [ -n "$need" ] && [ -n "$free" ] && [ "$free" -lt "$((need + need / 10))" ]; then
    echo "The snapshot needs $((need / 1048576)) MiB under $tmp_root and only $((free / 1048576)) MiB are free." >&2
    echo "Free some space or set RESTORE_TMPDIR to a disk with room; nothing was changed." >&2
    exit 1
  fi
fi

RESTORE_TARGET="$(mktemp -d "$tmp_root/$PROJECT-restore.XXXXXX")"
export RESTORE_TARGET
test_container="$PROJECT-restore-test-$$"
live_changes=false
db_moved=false
files_moved=false
old_db="${LIVE_DB}_before_restore_$(date -u +%Y%m%d%H%M%S)"

live_sql() {
  docker compose exec -T postgres psql -U oe -d postgres -v ON_ERROR_STOP=1 -At -c "$1"
}

# Put the live database and files back as they were before this restore.
undo() {
  echo "== The restore failed; putting the data from before it back" >&2
  docker compose stop app > /dev/null 2>&1 || true
  if [ "$db_moved" = true ]; then
    live_sql "select pg_terminate_backend(pid) from pg_stat_activity where datname = '$LIVE_DB' and pid <> pg_backend_pid()" > /dev/null 2>&1 || true
    docker compose exec -T postgres dropdb -U oe --if-exists --force "$LIVE_DB" || true
    live_sql "alter database \"$old_db\" rename to \"$LIVE_DB\"" || echo "Could not rename $old_db back to $LIVE_DB; it is still there." >&2
  fi
  if [ "$files_moved" = true ]; then
    helper -v "$FILES_VOLUME":/data "$HELPER_IMAGE" sh -c '
      cd /data && [ -d .restore-old ] || exit 0
      find . -mindepth 1 -maxdepth 1 ! -name .restore-old -exec rm -rf {} +
      find .restore-old -mindepth 1 -maxdepth 1 -exec mv {} . \;
      rmdir .restore-old' || echo "Could not put the old files back; they are in .restore-old in the $FILES_VOLUME volume." >&2
  fi
  docker compose start app || true
  echo "The platform is back on its data from before the restore." >&2
}

cleanup() {
  status=$?
  trap - EXIT
  if [ "$status" -ne 0 ] && [ "$live_changes" = true ]; then
    undo
  fi
  docker rm -fv "$test_container" > /dev/null 2>&1 || true
  # The restored files belong to the container's root; remove them the same way.
  helper -v "$RESTORE_TARGET":/r "$HELPER_IMAGE" sh -c 'find /r -mindepth 1 -delete' > /dev/null 2>&1 || true
  rmdir "$RESTORE_TARGET" 2> /dev/null || true
  exit "$status"
}
trap cleanup EXIT

echo "== Fetching snapshot '$snapshot'"
if [ "$mode" = test ]; then
  # The test proves the database restores; it has no use for the files.
  restic restore "$snapshot" --host "$PROJECT" --target /restore --include /backup/database
else
  restic restore "$snapshot" --host "$PROJECT" --target /restore
fi
# The dump comes back in a 0700 directory owned by the container's root, which
# an operator running this without root could not read. Hand the database part
# to the caller; the files keep the owners they were backed up with.
helper -v "$RESTORE_TARGET":/r "$HELPER_IMAGE" chown -R "$(id -u):$(id -g)" /r/backup/database
dump="$RESTORE_TARGET/backup/database/openestimate.dump"
files="$RESTORE_TARGET/backup/files"
[ -s "$dump" ] || { echo "The snapshot has no database dump." >&2; exit 1; }
if [ "$mode" = test ]; then
  file_count="$(restic ls "$snapshot" --host "$PROJECT" --json /backup/files | grep -c '"type":"file"' || true)"
  echo "Database dump: $(du -h "$dump" | cut -f1). Files in the snapshot: $file_count."
else
  # Counted inside a container: the restored tree keeps root's modes.
  read -r files_kb file_count < <(helper -v "$files":/f:ro "$HELPER_IMAGE" \
    sh -c 'test -d /f || exit 3; echo "$(du -sk /f | cut -f1) $(find /f -type f | wc -l)"') \
    || { echo "The snapshot has no files directory." >&2; exit 1; }
  echo "Database dump: $(du -h "$dump" | cut -f1). Files: $((files_kb / 1024)) MiB, $file_count files."
fi

counts_sql="select 'users', count(*) from oe_users_user union all select 'projects', count(*) from oe_projects_project order by 1"

# Fully validate every snapshot in an isolated database before offering to
# replace live data. A readable archive header alone does not prove restore.
echo "== Restoring the database into a throwaway PostgreSQL"
docker run -d --name "$test_container" -e POSTGRES_USER=oe -e POSTGRES_PASSWORD=restore-test -e PGPASSWORD=restore-test \
  -e POSTGRES_DB=openestimate "$PG_IMAGE" > /dev/null
# The image initializes through a temporary socket-only server. Require TCP
# so readiness cannot succeed before the final PostgreSQL server starts.
ready=false
for _ in $(seq 1 30); do
  if docker exec "$test_container" pg_isready -h 127.0.0.1 -U oe -d openestimate > /dev/null 2>&1; then
    ready=true
    break
  fi
  sleep 2
done
[ "$ready" = true ] || { echo "Restore-test PostgreSQL did not become ready." >&2; exit 1; }
docker exec -i "$test_container" pg_restore -h 127.0.0.1 -U oe -d openestimate --no-owner --exit-on-error < "$dump"

if [ "$mode" = "test" ]; then
  echo ""
  echo "Restored copy:"
  docker exec "$test_container" psql -h 127.0.0.1 -U oe -d openestimate -At -F ': ' -c "$counts_sql"
  echo "Live platform now:"
  docker compose exec -T postgres psql -U oe -d openestimate -At -F ': ' -c "$counts_sql" || true
  echo "Live files: $(helper -v "$FILES_VOLUME":/d:ro "$HELPER_IMAGE" sh -c 'find /d -type f | wc -l') files."
  echo ""
  echo "RESTORE TEST PASSED: snapshot '$snapshot' restores cleanly. Counts can be a little"
  echo "below the live ones by whatever was added since the backup ran."
  exit 0
fi

# The old files stay in the volume until the restored ones have proven
# themselves, so the volume has to hold both for a while.
volume_free_kb="$(helper -v "$FILES_VOLUME":/data "$HELPER_IMAGE" sh -c "df -Pk /data | awk 'NR == 2 { print \$4 }'" || true)"
if [ -n "$volume_free_kb" ] && [ "$volume_free_kb" -lt "$((files_kb + files_kb / 10))" ]; then
  echo "The files volume has $((volume_free_kb / 1024)) MiB free and the restored files need $((files_kb / 1024)) MiB beside the current ones." >&2
  echo "Nothing was changed." >&2
  exit 1
fi

echo ""
echo "This REPLACES the live database and all uploaded files of the $PROJECT stack with snapshot '$snapshot'."
echo "Anything entered since that backup is lost."
read -r -p "Type the domain (${PMPM_DOMAIN}) to go ahead: " answer
[ "$answer" = "$PMPM_DOMAIN" ] || { echo "Cancelled."; exit 1; }

live_changes=true
echo "== Stopping the app"
docker compose stop app

echo "== Replacing the database (the current one is kept as $old_db until the restore is proven)"
if [ -n "$(live_sql "select 1 from pg_database where datname = '$LIVE_DB'")" ]; then
  live_sql "select pg_terminate_backend(pid) from pg_stat_activity where datname = '$LIVE_DB' and pid <> pg_backend_pid()" > /dev/null
  db_moved=true
  live_sql "alter database \"$LIVE_DB\" rename to \"$old_db\""
fi
docker compose exec -T postgres createdb -U oe "$LIVE_DB"
docker compose exec -T postgres pg_restore -U oe -d "$LIVE_DB" --no-owner --exit-on-error < "$dump"

echo "== Replacing the files (the current ones are kept beside them until the restore is proven)"
files_moved=true
helper -v "$FILES_VOLUME":/data -v "$files":/src:ro "$HELPER_IMAGE" sh -c '
  set -e
  cd /data
  rm -rf .restore-new .restore-old
  mkdir .restore-new .restore-old
  cp -a /src/. .restore-new/
  find . -mindepth 1 -maxdepth 1 ! -name .restore-new ! -name .restore-old -exec mv {} .restore-old/ \;
  find .restore-new -mindepth 1 -maxdepth 1 -exec mv {} . \;
  rmdir .restore-new'

echo "== Starting the app on the restored data"
docker compose start app
health=""
healthy=false
for _ in $(seq 1 60); do
  health="$(timeout 20 docker compose exec -T app \
    curl -fsS --connect-timeout 5 --max-time 10 http://localhost:8080/api/health 2> /dev/null || true)"
  if grep -Eq '"status"[[:space:]]*:[[:space:]]*"healthy"' <<<"$health"; then
    healthy=true
    break
  fi
  sleep 5
done
if [ "$healthy" != true ]; then
  echo "The app did not report healthy on the restored data: $(head -c 600 <<<"${health:-<no answer>}")" >&2
  docker compose logs --tail 60 app >&2 || true
  exit 1
fi

# Proven: from here on the old copies are no longer needed.
live_changes=false
if [ "$db_moved" = true ]; then
  docker compose exec -T postgres dropdb -U oe --if-exists "$old_db" \
    || echo "Could not drop $old_db; drop it by hand once you are satisfied." >&2
fi
helper -v "$FILES_VOLUME":/data "$HELPER_IMAGE" rm -rf /data/.restore-old \
  || echo "Could not remove .restore-old from the $FILES_VOLUME volume; remove it by hand." >&2
docker compose exec -T postgres psql -U oe -d "$LIVE_DB" -At -F ': ' -c "$counts_sql"
echo "Restored snapshot '$snapshot'; the app reports healthy."
