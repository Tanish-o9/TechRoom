# TechRoom — Phase 7 Backup & Restore Guide

**Script:** `scripts/backup_staging.sh`  
**S3 Storage:** `aws_s3_bucket.backups` (SSE-AES256, Versioning enabled, Public Access blocked, 30-day lifecycle expiration)

---

## 1. What Is Backed Up

| Data Store | Mechanism | Covered | Not Covered |
| --- | --- | --- | --- |
| **PostgreSQL 16** | `pg_dump` compressed (`techroom_pg_<STAMP>.sql.gz`) + `gzip -t` integrity check | Users, channels, videos, transcripts, comments, reports, missions, rooms, audit logs | Uncommitted in-flight transactions |
| **Qdrant** | `POST /collections/techroom_transcripts/snapshots` (`qdrant_snapshot_<STAMP>.json`) | Snapshot trigger metadata & collection state | Raw `/qdrant/storage` binary files unless downloaded separately |
| **Redis / Caddy** | Persistent Docker volumes (`redis_data`, `caddy_data`) | Ephemeral sessions/rate-limits/ACME certs on host EBS | Not uploaded to S3 (regenerable) |

---

## 2. Executing a Staging Backup

```bash
export S3_BACKUP_BUCKET="<TERRAFORM_OUTPUT_BACKUP_BUCKET>"
export AWS_REGION="ap-south-1"
sudo -E bash /opt/techroom/app/scripts/backup_staging.sh
```

---

## 3. Isolated Restore Verification Procedure (Never Overwrite Active Staging DB)

1. Download backup from S3:
   ```bash
   aws s3 cp "s3://${S3_BACKUP_BUCKET}/postgres/techroom_pg_<STAMP>.sql.gz" /tmp/restore.sql.gz
   gzip -t /tmp/restore.sql.gz
   ```
2. Start an isolated temporary PostgreSQL 16 container:
   ```bash
   docker run -d --name techroom-pg-restore-test -e POSTGRES_PASSWORD=restoretest -p 55432:5432 postgres:16-alpine
   until docker exec techroom-pg-restore-test pg_isready -U postgres; do sleep 2; done
   ```
3. Restore & verify row counts:
   ```bash
   gunzip -c /tmp/restore.sql.gz | docker exec -i techroom-pg-restore-test psql -U postgres -d postgres
   docker exec techroom-pg-restore-test psql -U postgres -d postgres -c "\dt"
   ```
4. Tear down temporary container:
   ```bash
   docker rm -f techroom-pg-restore-test && rm -f /tmp/restore.sql.gz
   ```

**Current AWS S3 Execution Status:** **NOT EXECUTED** (AWS infrastructure not provisioned). Local/CI PG16 full-schema backup & restore remains verified in CI Run `47506628398`.
