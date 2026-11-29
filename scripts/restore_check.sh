#!/usr/bin/env bash
# Prove that a backup can be restored: load it into a scratch database next to the real one,
# check the tables came back with data and that the audit trail is intact, then drop the scratch
# database. The live database is never touched.
#
#   make backup
#   make restore-check FILE=backups/mlops-20260101T000000Z.dump
set -euo pipefail

file="${1:?usage: restore_check.sh <backup.dump>}"
[ -s "$file" ] || { echo "backup file is missing or empty: $file" >&2; exit 2; }

compose="${COMPOSE:-docker compose}"
scratch="restore_check_$$"
psql_admin() { $compose exec -T db sh -c "psql -v ON_ERROR_STOP=1 -U \"\$POSTGRES_USER\" -d postgres $*"; }
psql_scratch() { $compose exec -T db sh -c "psql -tA -v ON_ERROR_STOP=1 -U \"\$POSTGRES_USER\" -d $scratch -c \"$1\""; }

cleanup() { psql_admin "-c 'DROP DATABASE IF EXISTS $scratch'" >/dev/null 2>&1 || true; }
trap cleanup EXIT

echo "restoring $file into scratch database $scratch"
psql_admin "-c 'CREATE DATABASE $scratch'" >/dev/null
$compose exec -T db sh -c "pg_restore -U \"\$POSTGRES_USER\" -d $scratch --no-owner --exit-on-error" < "$file"

models=$(psql_scratch "select count(*) from model")
versions=$(psql_scratch "select count(*) from model_version")
audit=$(psql_scratch "select count(*) from audit_event")
revision=$(psql_scratch "select version_num from alembic_version")
trigger=$(psql_scratch "select count(*) from pg_trigger where tgname like '%audit%' and not tgisinternal")

echo "  models:            $models"
echo "  model versions:    $versions"
echo "  audit events:      $audit"
echo "  schema revision:   $revision"
echo "  audit triggers:    $trigger"

[ "$models" -gt 0 ] || { echo "FAILED: no models in the restored database" >&2; exit 1; }
[ "$audit" -gt 0 ] || { echo "FAILED: no audit events in the restored database" >&2; exit 1; }
[ "$trigger" -gt 0 ] || { echo "FAILED: the append-only audit trigger did not survive the restore" >&2; exit 1; }
echo "restore check passed"
