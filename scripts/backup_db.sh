#!/usr/bin/env bash
# Back up the PostgreSQL database with pg_dump, using the DB_* values in .env.
# Usage (from anywhere): scripts/backup_db.sh
# Writes backups/db-backup-YYYYMMDD-HHMMSS.dump and deletes backups older than
# BACKUP_RETENTION_DAYS (default 7; 0 keeps all).
# Restore: pg_restore --clean --no-owner -d <database> <file>.dump
set -euo pipefail

BACKEND_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${ENV_FILE:-$BACKEND_DIR/.env}"

if [ ! -f "$ENV_FILE" ]; then
  echo "Env file not found: $ENV_FILE" >&2
  exit 1
fi

# Read one KEY=value from .env without sourcing it (values may hold shell
# characters); strips surrounding quotes. Prints the default when unset.
env_value() {
  local value
  value="$(grep -E "^(export )?$1=" "$ENV_FILE" | tail -n 1 | cut -d= -f2-)" || true
  value="${value%$'\r'}"
  value="${value#\"}"; value="${value%\"}"
  value="${value#\'}"; value="${value%\'}"
  echo "${value:-$2}"
}

DB_NAME="$(env_value DB_NAME "")"
DB_USER="$(env_value DB_USER "")"
DB_HOST="$(env_value DB_HOST 127.0.0.1)"
DB_PORT="$(env_value DB_PORT 5432)"
BACKUP_DIR="$(env_value BACKUP_DIR "$BACKEND_DIR/backups")"
RETENTION_DAYS="$(env_value BACKUP_RETENTION_DAYS 7)"
# The password and SSL mode go through libpq's env vars, never the command line.
export PGPASSWORD="$(env_value DB_PASSWORD "")"
export PGSSLMODE="$(env_value DB_SSL_MODE require)"

if [ -z "$DB_NAME" ] || [ -z "$DB_USER" ]; then
  echo "DB_NAME and DB_USER must be set in $ENV_FILE" >&2
  exit 1
fi
if ! command -v pg_dump >/dev/null; then
  echo "pg_dump not found; install postgresql-client." >&2
  exit 1
fi

# A relative BACKUP_DIR is relative to backend/.
case "$BACKUP_DIR" in /*) ;; *) BACKUP_DIR="$BACKEND_DIR/$BACKUP_DIR" ;; esac
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

FILE="$BACKUP_DIR/db-backup-$(date +%Y%m%d-%H%M%S).dump"
# Leave no half-written file if pg_dump fails.
trap 'rm -f "$FILE"' ERR

echo "Backing up $DB_NAME@$DB_HOST:$DB_PORT to $FILE"
pg_dump --format=custom --no-owner --no-privileges \
  --host="$DB_HOST" --port="$DB_PORT" --username="$DB_USER" \
  --dbname="$DB_NAME" --file="$FILE"
trap - ERR

echo "Backup created: $FILE ($(du -h "$FILE" | cut -f1))"

if [ "$RETENTION_DAYS" -gt 0 ]; then
  find "$BACKUP_DIR" -maxdepth 1 -name 'db-backup-*.dump' \
    -mtime +"$RETENTION_DAYS" -print -delete
fi
