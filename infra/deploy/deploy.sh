#!/usr/bin/env bash
# Deploys the version in this release folder and restores the previous one if it fails.
# Started by ocb-deploy. The steps are described in docs/specs/M35-ci-cd.md §10.2.
# Standard output is public on GitHub: it gets step names and results only. Everything
# else goes to the log folder.
set -euo pipefail
umask 077

commit=$1
home=$OCB_HOME
previous=$(cat "$home/current" 2>/dev/null || true)
stamp=$(date -u +%Y%m%dT%H%M%SZ)
dump=$home/dumps/$stamp-$commit
settings=${OCB_RUNTIME_DIR:-/run/opencareerbazaar}/env
min_free_kb=$((5 * 1024 * 1024))
health_timeout=${OCB_HEALTH_TIMEOUT:-300}
app_services=(scheduler scraper-worker worker web api litellm mlflow)
databases=(POSTGRES_DB LLLM_POSTGRES_DB MLFLOW_POSTGRES_DB)

mkdir -p "$home/logs/deploy" "$home/dumps" "$home/caddy"
exec 3>&1 >>"$home/logs/deploy/$stamp-$commit.log" 2>&1
# A lost connection must not stop a deployment halfway.
trap '' HUP PIPE

say() {
  echo "== $*"
  echo "$*" >&3 || true
}

compose() {
  local version=$1
  shift
  OCB_VERSION=$version OCB_HOME=$home docker compose \
    --project-name opencareerbazaar \
    --project-directory "$home/releases/$version" \
    --file "$home/releases/$version/docker-compose.yml" \
    --file "$home/releases/$version/docker-compose.server.yml" \
    "$@" </dev/null
}

# --- settings -----------------------------------------------------------------

# Reads a value as Compose does: without quotes, and without a comment after it.
value_of() { # file, name
  sed -n "s/^$2=//p" "$1" | tail -n 1 | sed -E \
    -e "s/^[[:space:]]*'([^']*)'.*/\1/; t" \
    -e 's/^[[:space:]]*"([^"]*)".*/\1/; t' \
    -e 's/[[:space:]]+#.*//; s/^[[:space:]]+//; s/[[:space:]]+$//'
}

names_in() {
  grep -oE '^[A-Z][A-Z0-9_]*' "$1"
}

load_settings() { # reads the key from standard input
  local templates=$home/releases/$commit/infra/deploy bad=() name value
  age --decrypt --identity - --output "$settings.secrets" "$home/config/.secrets"
  { cat "$home/config/server.env"; echo; cat "$settings.secrets"; } >"$settings"
  rm -f "$settings.secrets"

  for name in $(names_in "$templates/server.env.example") $(names_in "$templates/secrets.example"); do
    [ -n "$(value_of "$settings" "$name")" ] || bad+=("$name")
  done
  for name in $(names_in "$templates/secrets.example"); do
    value=$(value_of "$settings" "$name")
    if [ -n "$value" ] && [ "$value" = "$(value_of "$home/releases/$commit/.env-example" "$name")" ]; then
      bad+=("$name (public example value)")
    fi
  done
  [ -f "$home/config/portals.yml" ] || bad+=("config/portals.yml")
  if [ ${#bad[@]} -gt 0 ]; then
    say "Missing or unsafe settings: $(printf '%s, ' "${bad[@]}" | sed 's/, $//')"
    return 1
  fi
  link_settings "$commit"
  [ -z "$previous" ] || link_settings "$previous"
}

link_settings() {
  ln -sfn "$settings" "$home/releases/$1/.env"
}

# --- building blocks ----------------------------------------------------------

check_space_and_pull() {
  local free
  free=$(df --output=avail "$home" | tail -n 1)
  if [ "$free" -lt "$min_free_kb" ]; then
    say "Not enough free disk space"
    return 1
  fi
  compose "$commit" pull --quiet
}

start_caddy() {
  cp "$home/releases/$1/infra/caddy/"* "$home/caddy/"
  chmod -R a+rX "$home/caddy"
  compose "$1" up -d --no-deps --wait caddy
  compose "$1" exec -T caddy caddy reload --config /etc/caddy/Caddyfile
}

close_site() {
  touch "$home/caddy/maintenance.on"
  start_caddy "$commit"
}

open_site() {
  rm -f "$home/caddy/maintenance.on"
}

start_data_services() {
  compose "$1" up -d --no-deps --wait postgres redis minio
}

in_postgres() { # command that may use the container's settings
  compose "$commit" exec -T postgres sh -c "$1"
}

dump_databases() {
  local name
  mkdir -p "$dump"
  for name in "${databases[@]}"; do
    in_postgres "pg_dump -U \"\$POSTGRES_USER\" --format=custom \"\$$name\"" >"$dump/$name.dump"
    restore_input "$dump/$name.dump" 'pg_restore --list' >/dev/null
  done
}

restore_input() { # file, command in the postgres container
  docker exec -i "$(compose "$commit" ps --quiet postgres)" sh -c "$2" <"$1"
}

restore_databases() {
  local name
  for name in "${databases[@]}"; do
    # shellcheck disable=SC2016  # expands in the container
    restore_input "$dump/$name.dump" \
      'pg_restore -U "$POSTGRES_USER" --clean --if-exists --create --exit-on-error -d postgres'
  done
}

migrate() {
  compose "$commit" run --rm --no-deps -T api alembic upgrade head
}

start_site() {
  compose "$1" up -d --no-deps litellm mlflow api web
}

start_workers() {
  compose "$1" up -d --no-deps worker scraper-worker
  compose "$1" up -d --no-deps scheduler
}

stop_app() {
  compose "$1" stop "${app_services[@]}"
}

wait_until_healthy() {
  local deadline=$((SECONDS + health_timeout))
  compose "$1" cp "$home/releases/$1/infra/deploy/health_check.py" api:/tmp/health_check.py
  until compose "$1" exec -T api python /tmp/health_check.py; do
    if [ "$SECONDS" -ge "$deadline" ]; then
      return 1
    fi
    sleep 3
  done
  compose "$1" exec -T api alembic current --check-heads
  compose "$1" exec -T api python -c \
    'from app.workers.celery_app import celery_app; celery_app.loader.import_default_modules()'
}

check_workers() {
  local name deadline=$((SECONDS + health_timeout))
  for name in worker scraper-worker; do
    # shellcheck disable=SC2016  # expands in the container
    until compose "$commit" exec -T "$name" sh -c \
      'celery -A app.workers.celery_app inspect ping --destination "celery@$(hostname)"'; do
      [ "$SECONDS" -lt "$deadline" ] || return 1
      sleep 3
    done
  done
  [ -n "$(compose "$commit" ps --quiet --status running scheduler)" ]
}

clean_up() {
  local path
  find "$home/dumps" -mindepth 1 -maxdepth 1 -type d | sort -r | tail -n +6 | xargs -r rm -rf
  for path in "$home/releases"/*; do
    case ${path##*/} in "$commit" | "$previous") ;; *) rm -rf "$path" ;; esac
  done
  # Every image in use belongs to a container of the running version.
  docker image prune --all --force
}

# --- failure ------------------------------------------------------------------

phase=unchanged

# Runs a recovery with errexit, which bash switches off inside conditions.
attempt() {
  set +e
  (
    set -e
    "$@"
  )
  attempt_result=$?
}

restart_previous() {
  start_caddy "$previous"
  start_data_services "$previous"
  start_site "$previous"
  wait_until_healthy "$previous"
  # Last, because the message for a failed recovery says that the site is closed.
  start_workers "$previous"
  open_site
}

restore_previous() {
  stop_app "$commit"
  restore_databases
  restart_previous
}

on_exit() {
  local result=$?
  trap - EXIT
  if [ "$result" -ne 0 ]; then
    case $phase in
      unchanged) say "FAILED. The site was not changed." ;;
      reopened) say "FAILED after reopening. The new version is running: check it by hand." ;;
      *)
        if [ -z "$previous" ]; then
          say "FAILED. This was the first deployment: the maintenance page stays on."
        else
          say "FAILED. Going back to the previous version."
          if [ "$phase" = migrated ]; then attempt restore_previous; else attempt restart_previous; fi
          if [ "$attempt_result" -eq 0 ]; then
            say "The previous version is running again."
          else
            say "GOING BACK FAILED TOO. The maintenance page stays on. Dump: $dump"
          fi
        fi
        ;;
    esac
  fi
  rm -f "$settings" "$settings.secrets"
  exit "$result"
}
trap on_exit EXIT

# --- deployment ---------------------------------------------------------------

say "Deploying $commit"
say "Checking the settings"
load_settings
say "Downloading the images"
check_space_and_pull

say "Closing the site"
phase=closed
close_site
say "Stopping the application"
[ -z "$previous" ] || stop_app "$previous"
start_data_services "${previous:-$commit}"
say "Saving the databases"
dump_databases

say "Updating the database"
phase=migrated
start_data_services "$commit"
migrate
say "Starting the new version"
start_site "$commit"
say "Checking the new version"
wait_until_healthy "$commit"

say "Opening the site"
phase=reopened
echo "$commit" >"$home/current.new"
mv "$home/current.new" "$home/current"
open_site
say "Starting the workers"
start_workers "$commit"
check_workers

clean_up || say "Warning: old versions could not be removed"
say "Done: $commit is running"
