#!/usr/bin/env bash
# Applies the Hub migrations (hub/supabase/migrations/*.sql) to the Hub database in file-name
# order, each one once, each in its own transaction. The applied versions are kept in
# factory.schema_migrations. Run by the deploy job of .github/workflows/hub.yml (D150).
#
# Needs psql and SUPABASE_DB_URL (a Postgres connection string). Without SUPABASE_DB_URL it
# prints one line and exits 0 (owner item O5). It never prints the connection string.
set -euo pipefail

if [ -z "${SUPABASE_DB_URL:-}" ]; then
  echo "Hub deploy skipped: the secret SUPABASE_DB_URL is missing (owner item O5)."
  exit 0
fi

if ! command -v psql >/dev/null 2>&1; then
  echo "error: psql is not on PATH" >&2
  exit 1
fi

migrations="$(cd "$(dirname "$0")" && pwd)/supabase/migrations"

run_psql() {
  psql "$SUPABASE_DB_URL" -X -q -v ON_ERROR_STOP=1 "$@"
}

run_psql <<'SQL'
set client_min_messages = warning;
create schema if not exists factory;
create table if not exists factory.schema_migrations (
  version text primary key,
  applied_at timestamptz not null default now()
);
alter table factory.schema_migrations enable row level security;
revoke all on table factory.schema_migrations from anon, authenticated;
SQL

applied_before="$(run_psql -A -t -c "select version from factory.schema_migrations")"

shopt -s nullglob
applied=0
kept=0
for file in "$migrations"/*.sql; do
  name="$(basename "$file")"
  if ! [[ "$name" =~ ^[0-9]{14}_[a-z0-9_]+\.sql$ ]]; then
    echo "error: migration $name is not named <14 digits>_<name>.sql" >&2
    exit 1
  fi
  version="${name%.sql}"
  if grep -qxF "$version" <<<"$applied_before"; then
    kept=$((kept + 1))
    continue
  fi
  echo "applying $name"
  {
    echo 'set client_min_messages = warning;'
    cat "$file"
    printf '\ninsert into factory.schema_migrations (version) values (%s);\n' "'$version'"
  } | run_psql --single-transaction -f -
  applied=$((applied + 1))
done

echo "Hub deploy: $applied migration(s) applied, $kept already in place."
