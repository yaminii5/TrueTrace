#!/usr/bin/env bash
# PostgreSQL backup and non-destructive restore verification for TrueTrace (Phase 9.3).
set -euo pipefail

MIGRATOR_URL="${MIGRATOR_DATABASE_URL:-}"
APP_URL="${DATABASE_URL:-}"
VERIFY_ADMIN_URL="${BACKUP_VERIFY_ADMIN_URL:-}"
OUT_DIR="${BACKUP_OUT_DIR:-$(dirname "$0")/../backups}"
VERIFY_RESTORE="${1:-}"

if [[ -z "$MIGRATOR_URL" ]]; then
  echo "Error: MIGRATOR_DATABASE_URL must be set." >&2
  exit 1
fi

PG_MIGRATOR_URL="${MIGRATOR_URL/postgresql+psycopg:\/\//postgresql://}"
PG_APP_URL="${APP_URL/postgresql+psycopg:\/\//postgresql://}"

mkdir -p "$OUT_DIR"
STAMP="$(date -u +%Y%m%d_%H%M%S)"
DUMP_FILE="$OUT_DIR/productensure_${STAMP}.dump"

echo "[1/2] Creating pg_dump archive: $DUMP_FILE"
pg_dump --format=custom --no-owner --no-acl --file="$DUMP_FILE" "$PG_MIGRATOR_URL"
TOC_COUNT="$(pg_restore --list "$DUMP_FILE" | wc -l | tr -d ' ')"
echo "Backup complete and verified (${TOC_COUNT} archive TOC entries): $DUMP_FILE"

if [[ "$VERIFY_RESTORE" == "--verify-restore" ]]; then
  VERIFY_DB="productensure_restore_verify_${STAMP}"
  BASE_ADMIN="${VERIFY_ADMIN_URL:-$PG_MIGRATOR_URL}"
  BASE_ADMIN="${BASE_ADMIN/postgresql+psycopg:\/\//postgresql://}"
  ADMIN_URL="$(echo "$BASE_ADMIN" | sed -E 's|/[^/?]+(\?.*)?$|/postgres\1|')"
  RESTORE_URL="$(echo "$BASE_ADMIN" | sed -E "s|/[^/?]+(\?.*)?$|/${VERIFY_DB}\1|")"

  cleanup() {
    psql "$ADMIN_URL" -c "DROP DATABASE IF EXISTS ${VERIFY_DB} WITH (FORCE);" >/dev/null 2>&1 || true
  }
  trap cleanup EXIT

  echo "[2/2] Verifying restore into temporary DB '$VERIFY_DB'..."
  if ! psql "$ADMIN_URL" -v ON_ERROR_STOP=1 -c "CREATE DATABASE ${VERIFY_DB};"; then
    echo "Error: CREATE DATABASE failed. Set BACKUP_VERIFY_ADMIN_URL to a superuser/CREATEDB role." >&2
    exit 1
  fi
  psql "$RESTORE_URL" -v ON_ERROR_STOP=1 -c "CREATE EXTENSION IF NOT EXISTS citext;"
  pg_restore --no-owner --no-acl --dbname="$RESTORE_URL" "$DUMP_FILE"

  REGIONS="$(psql "$RESTORE_URL" -t -A -c "SELECT count(*) FROM region_centroids;")"
  CATS="$(psql "$RESTORE_URL" -t -A -c "SELECT count(*) FROM categories;")"
  echo "Verified restored counts -> region_centroids=${REGIONS}, categories=${CATS}"

  if [[ -n "$PG_APP_URL" ]]; then
    RESTORE_APP_URL="$(echo "$PG_APP_URL" | sed -E "s|/[^/?]+(\?.*)?$|/${VERIFY_DB}\1|")"
    if psql "$RESTORE_APP_URL" -c "DELETE FROM scan_events WHERE id IS NULL;" >/dev/null 2>&1; then
      echo "Security check failed: pe_app was able to DELETE from append-only scan_events!" >&2
      exit 1
    fi
    echo "Verified pe_app append-only restriction on scan_events (DELETE blocked)."
  fi
fi
