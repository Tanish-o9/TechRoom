# TechRoom — Phase 7.2 Remote Terraform State

**Date:** 2026-12-05  
**Backend Type:** Amazon S3 (`infrastructure/aws/backend.tf`)  
**Status:** **CONFIGURED IN CODE (NOT INITIALIZED — AWAITING GATE B & TERRAFORM CLI)**

---

## 1. Configuration Details

- **State Bucket Naming**: `techroom-tfstate-<AWS_ACCOUNT_ID>-ap-south-1` (strictly separate from `techroom-staging-backups-<AWS_ACCOUNT_ID>-ap-south-1`).
- **State Key**: `staging/terraform.tfstate`
- **Encryption**: AES256 server-side encryption + `encrypt = true` in `backend "s3"`.
- **Locking**: Native S3 lockfile (`use_lockfile = true`, Terraform `>= 1.10`; no DynamoDB table required).
- **Bucket Security**: Public access blocked (`BlockPublicAcls`, `IgnorePublicAcls`, `BlockPublicPolicy`, `RestrictPublicBuckets`), versioning enabled, TLS-only bucket policy (`aws:SecureTransport == "false"` denied), and **no** destructive lifecycle expiration rules.
- **Secrets**: No plaintext provider secrets are stored in Terraform state (`aws_secretsmanager_secret.staging` creates the secret container only; values are populated out-of-band).

---

## 2. Bootstrap & Recovery Procedure

```bash
# 1. Bootstrap state bucket (once per AWS account/region, after GATE B approval)
bash scripts/aws/bootstrap_tf_state.sh

# 2. Create infrastructure/aws/backend.hcl (gitignored / not committed)
# bucket = "techroom-tfstate-<AWS_ACCOUNT_ID>-ap-south-1"

# 3. Initialize backend
cd infrastructure/aws
terraform init -backend-config=backend.hcl
```

- **State Backup & Recovery**: S3 versioning preserves prior state object versions; recover a corrupted state by listing object versions (`aws s3api list-object-versions`) and restoring the desired `VersionId` via `aws s3api get-object`.
