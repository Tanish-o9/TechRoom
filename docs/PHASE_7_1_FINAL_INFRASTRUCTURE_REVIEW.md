# TechRoom — Phase 7.1 Final Infrastructure Review

**Date:** 2026-12-05  
**Baseline Commit:** `0c41bf4` (`main`, uncommitted working tree)  
**Final Status:** **APPROVED FOR DEVELOPER REVIEW**

---

## 1. Files Reviewed

- **Terraform (`infrastructure/aws/`)**: `versions.tf`, `variables.tf`, `network.tf`, `compute.tf`, `storage_and_secrets.tf`, `iam.tf`, `outputs.tf`, `terraform.tfvars.example`
- **Docker & Network**: `docker-compose.prod.yml`, `docker-compose.staging.yml`, `docker-compose.gvisor.yml`, `Caddyfile`, `backend/Dockerfile`, `sandbox_runner/app.py`
- **Deployment & Backup Scripts**: `scripts/aws/bootstrap_staging.sh`, `scripts/aws/deploy_staging.sh`, `scripts/backup_staging.sh`
- **GitHub Actions**: `.github/workflows/deploy-staging.yml`

---

## 2. Issues Found

1. **GitHub OIDC `sub` Claim Mismatch (`infrastructure/aws/iam.tf`)**: `.github/workflows/deploy-staging.yml` declares `environment: staging`, which causes GitHub OIDC tokens to emit `sub = repo:Tanish-o9/TechRoom:environment:staging` rather than `ref:refs/heads/main`.
2. **Overly Broad SSM Status ARN (`infrastructure/aws/iam.tf`)**: `aws_iam_role_policy.github_ssm_deploy` combined `ssm:SendCommand` with `ssm:GetCommandInvocation` under `arn:aws:ssm:${var.aws_region}:${account_id}:*`.
3. **Missing S3 TLS-Only Policy & Accidental Deletion Guard (`infrastructure/aws/storage_and_secrets.tf`)**: `aws_s3_bucket.backups` lacked an explicit `aws:SecureTransport == false` deny policy, and `aws_s3_bucket.backups` / `aws_secretsmanager_secret.staging` lacked `lifecycle { prevent_destroy = true }`.
4. **OIDC Workflow Didn't Pin `EXPECTED_COMMIT`, Validate SHA Input, or Gate on CI (`.github/workflows/deploy-staging.yml`)**: `TARGET_COMMIT` was computed but not passed as `EXPECTED_COMMIT` to `deploy_staging.sh`, `inputs.commit_sha` lacked regex validation, and CI check-run verification was missing.
5. **Detached HEAD Failure on Repeated Rollback/Pinned Deploys (`scripts/aws/deploy_staging.sh`)**: Checking out `EXPECTED_COMMIT` left the repo in detached `HEAD`, causing subsequent runs to fail `git rev-parse --abbrev-ref HEAD != main`.

---

## 3. Issues Fixed

- **`infrastructure/aws/iam.tf`**: Updated GitHub OIDC `sub` condition to `repo:${var.github_repo}:environment:staging`; split `ssm:SendCommand` (scoped strictly to `aws_instance.staging.arn` and `AWS-RunShellScript`) from read-only `ssm:GetCommandInvocation` / `ssm:ListCommandInvocations`.
- **`infrastructure/aws/storage_and_secrets.tf`**: Added `aws_s3_bucket_policy.backups_tls_only` (`Deny` when `aws:SecureTransport == "false"`) and `lifecycle { prevent_destroy = true }` on `aws_s3_bucket.backups` and `aws_secretsmanager_secret.staging`.
- **`.github/workflows/deploy-staging.yml`**: Added `^[0-9a-fA-F]{7,40}$` validation on `TARGET_COMMIT`, added `gh api` verification that `backend-checks` and `frontend-checks` concluded `success` on `TARGET_COMMIT`, and passed `EXPECTED_COMMIT=${target_commit}` to `deploy_staging.sh`.
- **`scripts/aws/deploy_staging.sh`**: Replaced detached-HEAD-sensitive branch check with `git fetch origin "${EXPECTED_BRANCH}"`, `git merge-base --is-ancestor`, and `git checkout -B "${EXPECTED_BRANCH}"`.

---

## 4. Security Findings

- **Public Exposure**: Only Caddy publishes ports `80` and `443`; `aws_security_group.staging_web` allows only TCP `80`/`443` ingress (no SSH, DB, Redis, Qdrant, API, or sandbox ports).
- **Sandbox Isolation**: `sandbox_runner/app.py` executes untrusted code with `--network none`, `--user 65534:65534`, `--read-only`, `--cap-drop ALL`, `--security-opt no-new-privileges:true`, `--memory 128m`, `--cpus 0.5`, `--pids-limit 32`, and no Docker socket mount. EC2 enforces IMDSv2 with `http_put_response_hop_limit = 1`, blocking bridged containers from reaching `169.254.169.254`.
- **Secrets & IAM**: Least-privilege EC2 IAM role (`AmazonSSMManagedInstanceCore` + scoped Secrets Manager, S3, CloudWatch Logs); no hardcoded secrets; `/etc/techroom/staging.env` created at runtime with `0600`.

---

## 5. Test Results

| Check | Status | Details |
| --- | --- | --- |
| `terraform fmt` / `terraform validate` | **NOT AVAILABLE** | `terraform` binary not installed on Windows host |
| `tfsec` / `checkov` / `tflint` | **NOT AVAILABLE** | Static IaC scanners not installed on Windows host |
| `docker compose -f docker-compose.prod.yml -f docker-compose.staging.yml config -q` | **PASSED** | Exit code `0` |
| `bash -n` (`bootstrap_staging.sh`, `deploy_staging.sh`, `backup_staging.sh`) | **PASSED** | Exit code `0` via Git Bash |
| `ruff check` | **PASSED** | `All checks passed!` |
| `pytest backend/tests -v` | **PASSED** | `47 passed, 6 warnings in 176.26s` |
| `cd frontend; npx tsc --noEmit; npm run build` | **PASSED** | `tsc` clean; `vite build` built in `3.56s` |

---

## 6. Remaining Risks

- `terraform fmt` and `terraform validate` have not been executed locally because `terraform` is not installed on this machine; run them on a Terraform-equipped workstation/runner before `terraform apply`.
- Remote Terraform state backend (`S3` + state locking) is not configured yet (local state is used by default unless a `backend "s3"` block is added).
- `sandbox-runner` mounts `/var/run/docker.sock` unless paired with `docker-compose.gvisor.yml` (`runsc`).

---

## 7. Exact Commands Required for Provisioning (After Developer Approval)

```bash
# 1. Commit & push approved Phase 7 / 7.1 files
git add infrastructure/aws docker-compose.staging.yml Caddyfile scripts/aws scripts/backup_staging.sh .github/workflows/deploy-staging.yml docs/PHASE_7*
git commit -m "Phase 7 & 7.1: AWS staging Terraform IaC, hardened deploy/backup scripts, and review"
git push origin main

# 2. Format, validate, plan, and apply Terraform (on host with Terraform >= 1.5 + AWS creds)
cd infrastructure/aws
terraform fmt -check
terraform init
terraform validate
terraform plan -out=staging.tfplan
terraform apply staging.tfplan
```

---

## 8. Readiness for Developer Approval

**Yes — APPROVED FOR DEVELOPER REVIEW.** All code, script, Compose, and workflow issues found during review have been fixed and verified with all locally available tools.
