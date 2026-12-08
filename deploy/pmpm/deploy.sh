#!/usr/bin/env bash
# Pull the newest image CI built and restart the platform on it.
#
#   ./deploy.sh            update to the tag in .env (normally :main)
#   ./deploy.sh sha-abc123 update to one specific build
#
# Order matters (AUD-018). The new image is pulled while the running release
# keeps serving, so a registry outage changes nothing. Only then is a backup
# taken (it pauses the app for the dump) and the app restarted on the new
# image. The image the app ran on before is recorded in .deploy-previous-image,
# and when the new release does not come up healthy the app is put back on it
# and the public proxy restarted, so a bad release does not leave the site
# down. The schema may have moved on by then; if the previous release is not
# healthy either, the proxy stays stopped and ./restore.sh brings back the
# backup taken just before.
set -euo pipefail
# The absolute path of this script, so the lock below can run it again
# after the cd: `bash deploy/pmpm/deploy.sh` from elsewhere used to re-run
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

[ -f .env ] || { echo "No .env here. Copy .env.example to .env and fill it in first." >&2; exit 1; }

set -a; . ./.env; set +a
: "${PMPM_DOMAIN:?Set PMPM_DOMAIN in .env}"
: "${PMPM_PLATFORM_OWNER_USER_IDS:?Set PMPM_PLATFORM_OWNER_USER_IDS in .env to the owner administrator UUID(s); see the README private bootstrap}"
if [[ -z "${PMPM_PLATFORM_OWNER_USER_IDS//[[:space:],]/}" ]]; then
  echo "Set PMPM_PLATFORM_OWNER_USER_IDS in .env to the owner administrator UUID(s)." >&2
  exit 1
fi

# /api/health answers HTTP 200 even when it reports "degraded" - the database
# unreachable, an enabled module missing, the schema behind the models, the
# frontend build gone - so `curl -f` alone accepts a broken release. Require
# the payload to say "healthy". Every probe is bounded, so a hung app or proxy
# fails the deployment instead of stalling it.
app_health() {
  timeout 20 docker compose exec -T app \
    curl -fsS --connect-timeout 5 --max-time 10 http://localhost:8080/api/health 2>/dev/null
}
# On a PC (PMPM_DOMAIN=localhost) Caddy signs with its own local authority,
# which the host's curl does not trust, so every deploy there failed on a
# healthy app. A loopback name is checked without verifying the certificate;
# any real domain still is.
public_curl_flags=()
case "${PMPM_DOMAIN,,}" in
  localhost|*.localhost|127.0.0.1|::1|'[::1]') public_curl_flags=(-k) ;;
esac
public_health() {
  curl -fsS ${public_curl_flags[@]+"${public_curl_flags[@]}"} --connect-timeout 5 --max-time 10 "https://${PMPM_DOMAIN}/api/health" 2>/dev/null
}
is_healthy() {
  grep -Eq '"status"[[:space:]]*:[[:space:]]*"healthy"' <<<"$1"
}
show_health() {
  echo "$1 /api/health: $(head -c 600 <<<"${2:-<no answer>}")" >&2
}

# The tag .env names, before a tag on the command line overrides it for this
# attempt. A rollback goes back to it, so .env and the running release agree.
configured_tag="${PMPM_IMAGE_TAG:-main}"
requested_tag="${1:-}"
if [ -n "$requested_tag" ]; then
  [[ "$requested_tag" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$ ]] || {
    echo "Invalid image tag." >&2; exit 1;
  }
  # Override Compose for this attempt. Persist only after a healthy deployment.
  export PMPM_IMAGE_TAG="$requested_tag"
fi

image="${PMPM_IMAGE:-ghcr.io/pmcontrol1/pm-control-erp}"
running="$(docker compose ps --status running --services 2>/dev/null || true)"
caddy_was_running=false
grep -qx caddy <<<"$running" && caddy_was_running=true
# The image the running app was started from, by ID, so it can be put back
# even after the pull below has moved its tag on to the new build.
previous_image=""
if grep -qx app <<<"$running"; then
  container="$(docker compose ps -q app 2>/dev/null | head -n 1 || true)"
  [ -z "$container" ] || previous_image="$(docker inspect --format '{{.Image}}' "$container" 2>/dev/null || true)"
fi
if [ -n "$previous_image" ]; then
  printf '%s %s\n' "$previous_image" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > .deploy-previous-image
  echo "Running release: $previous_image (saved in .deploy-previous-image)"
fi

echo "== Pulling $image:${PMPM_IMAGE_TAG:-main}"
# Nothing has been stopped yet: if the pull fails, the running release and
# its proxy carry on as they were.
docker compose pull app

if [ -n "${RESTIC_REPOSITORY:-}" ] && grep -qx postgres <<<"$running"; then
  echo "== Backup before updating"
  ./backup.sh
fi

# Put the app back on the image it ran before and, when that is healthy, the
# proxy back up if it was. Called only once the new release has failed.
roll_back() {
  if [ -z "$previous_image" ]; then
    echo "No earlier release was running, so there is nothing to roll back to; the public proxy stays stopped." >&2
    return 1
  fi
  echo "== Rolling back to $previous_image" >&2
  # Retag the configured tag to the old image so that a later plain
  # `docker compose up -d` starts the release that works, not the failed one.
  docker tag "$previous_image" "$image:$configured_tag"
  docker compose stop caddy
  PMPM_IMAGE_TAG="$configured_tag" docker compose up -d postgres app
  local back=""
  for _ in $(seq 1 60); do
    back="$(app_health || true)"
    if is_healthy "$back"; then
      if [ "$caddy_was_running" = true ]; then
        PMPM_IMAGE_TAG="$configured_tag" docker compose up -d caddy
      fi
      echo "Rolled back: the earlier release is running again and .env is unchanged." >&2
      return 0
    fi
    sleep 5
  done
  show_health "Rolled-back app" "$back"
  echo "The earlier release is not healthy either, so the public proxy stays stopped." >&2
  echo "The database may already be on the new release's schema: ./restore.sh restores the backup taken before this deploy." >&2
  return 1
}

echo "== Starting the private app"
# A previous proxy must not expose the app during bootstrap verification.
docker compose stop caddy
docker compose up -d postgres app
ready=false
health=""
for _ in $(seq 1 60); do
  health="$(app_health || true)"
  if is_healthy "$health"; then
    ready=true
    break
  fi
  sleep 5
done
if [ "$ready" != true ]; then
  echo "The new release did not report healthy; it is not put behind the public proxy." >&2
  show_health "Last app" "$health"
  docker compose logs --tail 60 app >&2
  roll_back || true
  exit 1
fi

# Never expose a fresh-install registration endpoint to the Internet: its
# first registrant becomes administrator. Bootstrap privately via README first.
if ! timeout 60 docker compose exec -T app python - <<'PYTHON'
import asyncio
import os
import re
import uuid
from app.database import async_session_factory
from app.modules.ai import workspace
from app.modules.users.repository import UserRepository

# The app skips an entry that is not a UUID rather than lose every owner over
# it (AUD-107). A deploy is where a person is there to fix it, so it stops.
def not_a_uuid(part):
    try:
        uuid.UUID(part)
    except ValueError:
        return True
    return False

parts = re.split(r"[\s,]+", os.environ.get("PLATFORM_OWNER_USER_IDS", "").strip())
bad = [part for part in parts if part and not_a_uuid(part)]
if bad:
    raise SystemExit(
        f"PMPM_PLATFORM_OWNER_USER_IDS has {len(bad)} entr{'y that is' if len(bad) == 1 else 'ies that are'} "
        "not an account UUID. Correct it in .env, recreate the app, then retry."
    )

async def check():
    async with async_session_factory() as session:
        users = UserRepository(session)
        if not await users.has_admin():
            raise SystemExit("No active administrator. Follow the README bootstrap before starting Caddy.")
        for owner_id in workspace.owner_user_ids():
            user = await users.get_by_id(owner_id)
            if user and await workspace.is_owner(session, {"sub": str(user.id)}):
                return
        raise SystemExit(
            "No configured active platform owner. Set PMPM_PLATFORM_OWNER_USER_IDS to an existing "
            "active administrator UUID, recreate the app, then retry. See the README private bootstrap."
        )

asyncio.run(check())
PYTHON
then
  docker compose stop caddy
  exit 1
fi

docker compose up -d caddy
echo "== Waiting for the app and public HTTPS endpoint to answer"
public=""
for i in $(seq 1 60); do
  health="$(app_health || true)"
  public="$(public_health || true)"
  if is_healthy "$health" && is_healthy "$public"; then
    echo "Up after $((i * 5)) s."
    head -c 300 <<<"$health"; echo
    if [ -n "$requested_tag" ]; then
      if grep -q '^PMPM_IMAGE_TAG=' .env; then
        sed -i "s/^PMPM_IMAGE_TAG=.*/PMPM_IMAGE_TAG=$requested_tag/" .env
      else
        echo "PMPM_IMAGE_TAG=$requested_tag" >> .env
      fi
    fi
    echo "Open https://${PMPM_DOMAIN}"
    exit 0
  fi
  sleep 5
done

echo "The app or public HTTPS endpoint did not report healthy." >&2
show_health "Last app" "$health"
show_health "Last public" "$public"
echo "Last app/Caddy logs:" >&2
docker compose logs --tail 60 app caddy >&2
roll_back || true
exit 1
