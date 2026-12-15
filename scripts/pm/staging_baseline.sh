#!/usr/bin/env bash
# Print what a PM Control stack runs on, changing nothing (T01, STAGING.md).
#
#   scripts/pm/staging_baseline.sh                  the stack in deploy/pmpm
#   scripts/pm/staging_baseline.sh DIR              the stack whose .env is in DIR
#   scripts/pm/staging_baseline.sh --fingerprint    also count the documents and
#                                                   hash their files, to compare
#                                                   before a backup and after a
#                                                   restore
#
# Prints the Compose project, the app image and its digest, the data volumes,
# the CAD/BIM converters and Tesseract languages the app finds, the PostgreSQL
# extensions, whether Docker can hand a GPU to a container, how long the app
# took to start, memory use, and the background jobs pending or running.
#
# Read-only. It inspects containers, runs SELECTs and reads logs. The GPU probe
# starts one throwaway container (--rm, the stack's own PostgreSQL image) that
# runs nvidia-smi or nothing and exits.
set -euo pipefail

fingerprint=false
deploy_dir=""
for arg in "$@"; do
  case "$arg" in
    --fingerprint) fingerprint=true ;;
    -h|--help) sed -n '2,17p' "$0"; exit 0 ;;
    *) deploy_dir="$arg" ;;
  esac
done
if [ -z "$deploy_dir" ]; then
  deploy_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)/deploy/pmpm"
fi
cd "$deploy_dir"

section() { printf '\n== %s\n' "$1"; }
unavailable() { echo "  unavailable: $1"; }
psql_q() {
  docker compose exec -T postgres psql -U oe -d openestimate -At -F ' ' -v ON_ERROR_STOP=1 -c "$1"
}

config="$(docker compose config)" || { echo "docker compose config failed in $deploy_dir; fix .env first." >&2; exit 1; }
project="$(sed -n '1s/^name: //p' <<<"$config")"
echo "PM Control stack baseline, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "Project: ${project:-unknown}   Folder: $deploy_dir"

app_id="$(docker compose ps -q app 2> /dev/null | head -n 1 || true)"
postgres_id="$(docker compose ps -q postgres 2> /dev/null | head -n 1 || true)"

# `config --images SERVICE` also lists the images of the services it depends
# on, so the app's own image is the one that is not postgres's.
postgres_image="$(docker compose config --images postgres 2> /dev/null | head -n 1 || true)"
app_image="$(docker compose config --images app 2> /dev/null | grep -vxF -- "${postgres_image:-/}" | head -n 1 || true)"

section "Image"
echo "  configured: ${app_image:-unknown}"
if [ -n "$app_id" ]; then
  image_id="$(docker inspect --format '{{.Image}}' "$app_id")"
  echo "  running:    $image_id"
  docker image inspect --format '  digests:    {{join .RepoDigests " "}}
  revision:   {{index .Config.Labels "org.opencontainers.image.revision"}}
  built:      {{.Created}}' "$image_id" 2> /dev/null || unavailable "image $image_id is not in the local store"
else
  unavailable "the app container is not running"
fi

section "Data volumes"
docker volume ls --filter "label=com.docker.compose.project=$project" --format '  exists:  {{.Name}}' || true
for id in "$postgres_id" "$app_id"; do
  [ -n "$id" ] || continue
  docker inspect --format '{{range .Mounts}}  mounted: {{.Name}} -> {{.Destination}} ({{.Type}}){{"\n"}}{{end}}' "$id" | sed '/^$/d'
done
[ -z "$postgres_id" ] || echo "  database size: $(docker compose exec -T postgres du -sh /var/lib/postgresql/data | cut -f1)"
[ -z "$app_id" ] || echo "  files size:    $(docker compose exec -T app du -sh /data | cut -f1)"

section "CAD/BIM converters (as the app finds them)"
if [ -n "$app_id" ]; then
  docker compose exec -T app python - <<'PY' || unavailable "the converter lookup failed"
from app.modules.boq.cad_import import CONVERTERS, find_converter

for ext in sorted(CONVERTERS):
    print(f"  {ext}: {find_converter(ext) or 'not installed'}")
PY
else
  unavailable "the app container is not running"
fi

section "Tesseract"
if [ -n "$app_id" ]; then
  # shellcheck disable=SC2016 # expanded by the container's shell
  docker compose exec -T app sh -c '
    if command -v tesseract > /dev/null 2>&1; then
      echo "  $(tesseract --version 2>&1 | head -n 1)"
      echo "  languages: $(tesseract --list-langs 2>&1 | tail -n +2 | tr "\n" " ")"
    else
      echo "  not installed in the app image"
    fi' || unavailable "could not run a command in the app container"
else
  unavailable "the app container is not running"
fi

section "PostgreSQL extensions"
if [ -n "$postgres_id" ]; then
  echo "  server: $(psql_q 'show server_version' 2> /dev/null || echo unknown)"
  echo "  available: $(psql_q 'select count(*) from pg_available_extensions' 2> /dev/null || echo '?') extensions"
  psql_q "select '  ' || n || ': ' || coalesce((select default_version from pg_available_extensions where name = n), 'NOT AVAILABLE')
            || coalesce(' (installed ' || (select extversion from pg_extension where extname = n) || ')', '')
          from unnest(array['vector', 'pg_trgm', 'unaccent']) as n" 2> /dev/null || unavailable "query failed"
  echo "  installed: $(psql_q "select string_agg(extname || ' ' || extversion, ', ' order by extname) from pg_extension" 2> /dev/null || echo '?')"
else
  unavailable "the postgres container is not running"
fi

section "GPU visible to Docker"
probe_image="$postgres_image"
if [ -z "$probe_image" ]; then
  unavailable "no image to probe with"
elif gpus="$(docker run --rm --gpus all --entrypoint nvidia-smi "$probe_image" -L 2>&1)"; then
  echo "  yes"
  sed 's/^/  /' <<<"$gpus"
elif probe="$(docker run --rm --gpus all --entrypoint true "$probe_image" 2>&1)"; then
  echo "  yes (a GPU can be attached; nvidia-smi was not injected into the probe)"
else
  echo "  no: $(tail -n 1 <<<"${probe:-$gpus}")"
fi

section "Startup"
if [ -n "$app_id" ]; then
  started="$(docker inspect --format '{{.State.StartedAt}}' "$app_id")"
  echo "  container started: $started, health now: $(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$app_id")"
  ready="$(docker logs --timestamps --since "$started" "$app_id" 2>&1 | grep -m 1 'Application startup complete' || true)"
  if [ -n "$ready" ]; then
    ready_at="${ready%% *}"
    ready_s="$(date -d "$ready_at" +%s 2> /dev/null || true)"
    started_s="$(date -d "$started" +%s 2> /dev/null || true)"
    if [[ "$ready_s" =~ ^[0-9]+$ && "$started_s" =~ ^[0-9]+$ ]]; then
      echo "  ready (Application startup complete): $ready_at, $((ready_s - started_s)) s after the container started"
    else
      echo "  ready (Application startup complete): $ready_at"
    fi
  else
    unavailable "no 'Application startup complete' line since the container started"
  fi
else
  unavailable "the app container is not running"
fi

section "Memory"
mem_total="$(docker info --format '{{.MemTotal}}' 2> /dev/null || true)"
if [[ "$mem_total" =~ ^[0-9]+$ ]]; then
  echo "  available to Docker: $((mem_total / 1048576)) MiB"
else
  echo "  available to Docker: unknown"
fi
mapfile -t ids < <(docker compose ps -q 2> /dev/null || true)
if [ "${#ids[@]}" -gt 0 ]; then
  docker stats --no-stream --format '  {{.Name}}: {{.MemUsage}} ({{.MemPerc}}), CPU {{.CPUPerc}}' "${ids[@]}"
else
  unavailable "no container of $project is running"
fi

section "Active jobs (oe_job_run: pending, started, retry)"
if [ -n "$postgres_id" ]; then
  if active="$(psql_q "select '  ' || kind || ' ' || status || ': ' || count(*) from oe_job_run
                       where status in ('pending', 'started', 'retry') group by kind, status order by kind, status" 2>&1)"; then
    echo "${active:-  none}"
  else
    unavailable "$(tail -n 1 <<<"$active")"
  fi
else
  unavailable "the postgres container is not running"
fi

if [ "$fingerprint" = true ]; then
  section "Fingerprint (compare before a backup and after a restore)"
  if [ -n "$postgres_id" ] && [ -n "$app_id" ]; then
    echo "  documents: $(psql_q 'select count(*) from oe_documents_document')"
    # Each document's stored file, hashed by document id: the same backup
    # restored gives the same lines, so the same digest.
    listing="$(psql_q "select id || ' ' || file_path from oe_documents_document order by id" \
      | docker compose exec -T app sh -c '
          while read -r id path; do
            if [ -f "$path" ]; then echo "$id $(sha256sum "$path" | cut -d " " -f 1)"; else echo "$id MISSING"; fi
          done')"
    echo "  document files: $(grep -c . <<<"$listing" || true), missing: $(grep -c ' MISSING$' <<<"$listing" || true)"
    echo "  document files digest: $(sha256sum <<<"$listing" | cut -d ' ' -f 1)"
    # Every file in the files volume, for a wider look. The app writes some
    # of its own at start, so this one can differ after a restart.
    # shellcheck disable=SC2016 # expanded by the container's shell
    docker compose exec -T app sh -c '
      cd /data
      echo "  files in /data: $(find . -type f | wc -l)"
      echo "  /data digest: $(find . -type f -print0 | sort -z | xargs -0 -r sha256sum | sha256sum | cut -d " " -f 1)"'
  else
    unavailable "the stack is not running"
  fi
fi
