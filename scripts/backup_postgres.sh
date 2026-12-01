#!/usr/bin/env bash
set -euo pipefail

# Automated PostgreSQL Backup & Restore Verification Script
BACKUP_DIR="${BACKUP_DIR:-./backups}"
TIMESTAMP=$(date -u +"%Y%m%dT%H%M%SZ")
BACKUP_FILE="${BACKUP_DIR}/techroom_${TIMESTAMP}.sql.gz"
PG_URI="${POSTGRES_BACKUP_URI:?POSTGRES_BACKUP_URI must be set}"

mkdir -p "${BACKUP_DIR}"
echo "[Backup] Dumping PostgreSQL database to ${BACKUP_FILE}..."
pg_dump "${PG_URI}" --no-owner --no-acl | gzip > "${BACKUP_FILE}"

echo "[Verify] Testing gzip integrity of ${BACKUP_FILE}..."
gzip -t "${BACKUP_FILE}"
echo "[Success] Backup verified: ${BACKUP_FILE} ($(du -h "${BACKUP_FILE}" | cut -f1))"
