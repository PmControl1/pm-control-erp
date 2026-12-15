#!/usr/bin/env bash
# Back up everything the platform keeps, to the off-server repository in .env.
#
#   1. a pg_dump of the database (checked readable before it is kept)
#   2. the app's files volume: uploaded documents, drawings, generated PDFs
#
# Both go into one encrypted restic snapshot, then old snapshots are thinned to
# 14 daily, 8 weekly and 12 monthly. On Sundays a sample of the stored data is
# re-read to prove the repository is intact.
#
# Run nightly by the pmpm-backup.timer systemd unit (see README.md), and by
# deploy.sh before every update. Safe to run by hand at any time.
set -euo pipefail
# The absolute path of this script, so the lock below can run it again
# after the cd: `bash deploy/pmpm/backup.sh` from elsewhere used to re-run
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

# Compose has to act on this same project. The staging override names its
# project (name: pmpmlab), and when .env does not repeat it in
# COMPOSE_PROJECT_NAME the database below would be one project's and the files
# volume and snapshots another's. A staging override on the office's own
# project name is refused for the same reason (STAGING.md).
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
STAGING="${BACKUP_STAGING:-/var/backups/$PROJECT}"
FILES_VOLUME="${PROJECT}_app_data"
# A repository on this server's own disk, named by an absolute path (a staging
# copy's, say), is mounted into the restic container at that same path.
repository_mount=()
case "$RESTIC_REPOSITORY" in
  /*) mkdir -p "$RESTIC_REPOSITORY"; repository_mount=(-v "$RESTIC_REPOSITORY:$RESTIC_REPOSITORY") ;;
esac

ping() {
  [ -n "${BACKUP_PING_URL:-}" ] || return 0
  curl -fsS -m 10 --retry 3 -o /dev/null "${BACKUP_PING_URL}$1" || true
}
resume_app=false
cleanup() {
  status=$?
  trap - EXIT
  if [ "$resume_app" = true ]; then
    echo "== Restarting the app"
    docker compose start app || status=1
  fi
  if [ "$status" -ne 0 ]; then
    ping /fail
    echo "BACKUP FAILED" >&2
  fi
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# No -i: restic reads nothing from stdin here, and an attached stdin swallowed
# whatever was piped into this script, the typed confirmation included (AUD-067).
restic() {
  docker run --rm \
    -e RESTIC_REPOSITORY -e RESTIC_PASSWORD -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY \
    -v "${PROJECT}_restic_cache":/root/.cache/restic \
    ${repository_mount[@]+"${repository_mount[@]}"} \
    -v "$STAGING":/backup/database:ro \
    -v "$FILES_VOLUME":/backup/files:ro \
    "$RESTIC_IMAGE" "$@"
}

mkdir -p "$STAGING"
chmod 700 "$STAGING"

# Prepare network access and images before taking the app offline.
docker volume inspect "$FILES_VOLUME" > /dev/null
docker pull "$RESTIC_IMAGE" > /dev/null
echo "== Opening the backup repository"
if ! restic cat config > /dev/null 2>&1; then
  echo "No repository at $RESTIC_REPOSITORY yet: creating it."
  restic init
fi
# Another instance's repository is not this one's to thin or lock. forget
# --prune and check take the repository's exclusive lock, so a staging copy
# sharing the office's repository could make the office's nightly backup fail.
# Read first, then search: see the pipefail note at `docker compose ps` below.
if [ "$PROJECT" != pmpm ]; then
  office_snapshots="$(restic snapshots --host pmpm --latest 1 --json 2> /dev/null || true)"
  if grep -q '"id"' <<<"$office_snapshots"; then
    echo "RESTIC_REPOSITORY holds the office deployment's backups (host pmpm). Give $PROJECT a repository of its own (STAGING.md)." >&2
    exit 1
  fi
fi

# The DB and files must describe the same point in time. No app writers may
# run between pg_dump and the end of the files snapshot. Keep this pilot
# maintenance window at night; EXIT also restarts the app if a command fails.
# Read the list first: under pipefail, `docker compose ps | grep -q` fails
# whenever grep exits on its match before docker has finished writing, and
# the app then went unpaused for the snapshot.
running="$(docker compose ps --status running --services)"
if grep -qx app <<<"$running"; then
  resume_app=true
  echo "== Stopping the app for a consistent database/files snapshot"
  docker compose stop app
fi

echo "== $(date -u +%FT%TZ) Dumping the database"
docker compose exec -T postgres pg_dump -U oe -d openestimate --format=custom --compress=6 \
  > "$STAGING/openestimate.dump.tmp"
# A failed pg_dump has already stopped the script (set -e, pipefail). This
# also refuses a file whose header cannot be read, before it replaces the
# last good dump.
docker compose exec -T postgres pg_restore --list < "$STAGING/openestimate.dump.tmp" > /dev/null
mv "$STAGING/openestimate.dump.tmp" "$STAGING/openestimate.dump"
ls -lh "$STAGING/openestimate.dump"

echo "== Uploading"
restic backup /backup --host "$PROJECT" --tag nightly
if [ "$resume_app" = true ]; then
  docker compose start app
  resume_app=false
fi

echo "== Thinning old snapshots"
restic forget --host "$PROJECT" --keep-daily 14 --keep-weekly 8 --keep-monthly 12 --prune

if [ "$(date +%u)" = "7" ]; then
  echo "== Sunday: re-reading 5 % of the stored data"
  restic check --read-data-subset=5%
fi

restic snapshots --host "$PROJECT" --latest 3
ping ""
echo "== $(date -u +%FT%TZ) Backup done"
