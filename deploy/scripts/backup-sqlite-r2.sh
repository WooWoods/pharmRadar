#!/usr/bin/env bash
set -euo pipefail

# Fallback cron backup script for SQLite -> Cloudflare R2 via rclone.
# Uses sqlite3 .backup for a consistent online snapshot and deletes local
# temporary files immediately after upload so small VPS disks stay clean.

DB_PATH="${DB_PATH:-/opt/pharm_intelligence/backend/data/pharm_intelligence.db}"
R2_REMOTE="${R2_REMOTE:-r2:pharmradar-backup/sqlite}"
TMP_DIR="$(mktemp -d)"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
TMP_DB="${TMP_DIR}/pharm_intelligence.db"
TMP_GZ="${TMP_DB}.gz"

cleanup() {
  rm -rf "${TMP_DIR}"
}
trap cleanup EXIT

if [[ ! -f "${DB_PATH}" ]]; then
  echo "Database not found: ${DB_PATH}" >&2
  exit 1
fi

sqlite3 "${DB_PATH}" ".backup '${TMP_DB}'"
gzip -9 "${TMP_DB}"
rclone copyto "${TMP_GZ}" "${R2_REMOTE}/pharm_intelligence-${TIMESTAMP}.db.gz"
rclone copyto "${TMP_GZ}" "${R2_REMOTE}/pharm_intelligence-latest.db.gz"
echo "Uploaded ${TIMESTAMP} snapshot to ${R2_REMOTE}"
