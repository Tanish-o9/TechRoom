#!/usr/bin/env bash
set -euo pipefail

# Combined PostgreSQL + Qdrant staging backup with integrity check,
# local retention pruning, and optional encrypted S3 upload.

BACKUP_DIR="${BACKUP_DIR:-./backups}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
S3_BACKUP_BUCKET="${S3_BACKUP_BUCKET:-}"
AWS_REGION="${AWS_REGION:-ap-south-1}"
COMPOSE_FILES="${COMPOSE_FILES:--f docker-compose.prod.yml -f docker-compose.staging.yml}"
ENV_FILE="${ENV_FILE:-/etc/techroom/staging.env}"

mkdir -p "${BACKUP_DIR}"
STAMP="$(date -u +%Y%m%d_%H%M%SZ)"
PG_OUT="${BACKUP_DIR}/techroom_pg_${STAMP}.sql.gz"
QDRANT_META="${BACKUP_DIR}/qdrant_snapshot_${STAMP}.json"

echo "[1/4] Backing up PostgreSQL..."
if [ -f "${ENV_FILE}" ] && command -v docker >/dev/null 2>&1; then
  docker compose --env-file "${ENV_FILE}" ${COMPOSE_FILES} exec -T postgres \
    pg_dump -U "${PGUSER:-techroom}" -d "${PGDATABASE:-techroom}" | gzip -c > "${PG_OUT}"
else
  pg_dump -h "${PGHOST:-127.0.0.1}" -U "${PGUSER:-techroom}" -d "${PGDATABASE:-techroom}" | gzip -c > "${PG_OUT}"
fi

echo "[2/4] Validating PostgreSQL backup archive..."
gzip -t "${PG_OUT}"
if [ ! -s "${PG_OUT}" ]; then
  echo "PostgreSQL backup file is empty: ${PG_OUT}" >&2
  exit 1
fi

echo "[3/4] Triggering Qdrant collection snapshot..."
QDRANT_URL="${QDRANT_URL:-http://127.0.0.1:6333}"
if [ -n "${QDRANT_API_KEY:-}" ]; then
  curl -fsS -X POST -H "api-key: ${QDRANT_API_KEY}" \
    "${QDRANT_URL}/collections/techroom_transcripts/snapshots" -o "${QDRANT_META}"
else
  curl -fsS -X POST "${QDRANT_URL}/collections/techroom_transcripts/snapshots" -o "${QDRANT_META}"
fi
test -s "${QDRANT_META}"

echo "[4/4] Uploading to encrypted S3 bucket (if configured) & pruning local backups..."
if [ -n "${S3_BACKUP_BUCKET}" ]; then
  aws s3 cp "${PG_OUT}" "s3://${S3_BACKUP_BUCKET}/postgres/techroom_pg_${STAMP}.sql.gz" \
    --region "${AWS_REGION}" --sse AES256
  aws s3 cp "${QDRANT_META}" "s3://${S3_BACKUP_BUCKET}/qdrant/qdrant_snapshot_${STAMP}.json" \
    --region "${AWS_REGION}" --sse AES256
fi

find "${BACKUP_DIR}" -type f -mtime +"${RETENTION_DAYS}" -delete
echo "Backup completed and verified (stamp=${STAMP}, dir=${BACKUP_DIR})"
