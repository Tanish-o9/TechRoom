#!/usr/bin/env bash
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-./backups}"
mkdir -p "$BACKUP_DIR"
STAMP="$(date +%Y%m%d_%H%M%S)"

echo "[1/2] Backing up PostgreSQL..."
pg_dump -h "${PGHOST:-127.0.0.1}" -U "${PGUSER:-techroom}" -d "${PGDATABASE:-techroom}" \
  -f "${BACKUP_DIR}/techroom_pg_${STAMP}.sql"

echo "[2/2] Triggering Qdrant collection snapshot..."
QDRANT_URL="${QDRANT_URL:-http://127.0.0.1:6333}"
curl -fsS -X POST "${QDRANT_URL}/collections/techroom_transcripts/snapshots" \
  -o "${BACKUP_DIR}/qdrant_snapshot_${STAMP}.json"

echo "Backup completed in ${BACKUP_DIR} (stamp=${STAMP})"
