# TechRoom — Phase 7 Security Validation Report

**Date:** 2026-12-05  
**Scope:** AWS IaC, Network Isolation, Secrets Handling, Application Security Controls

---

## 1. AWS Infrastructure & Network Controls (Defined in `infrastructure/aws/`)

- **Security Group (`aws_security_group.staging_web`)**: Exposes **only** TCP `80` and `443` publicly to Caddy. Zero public SSH (`22`), PostgreSQL (`5432`), Redis (`6379`), Qdrant (`6333`/`6334`), FastAPI (`8000`), or `sandbox-runner` (`9000`) ports.
- **Administrative Access**: AWS Systems Manager Session Manager (`AmazonSSMManagedInstanceCore`) with **no SSH keypair** and **IMDSv2 enforced** (`http_tokens = "required"`).
- **Least-Privilege IAM (`aws_iam_role_policy.staging_least_privilege`)**: Scoped strictly to `aws_secretsmanager_secret.staging.arn`, `aws_s3_bucket.backups.arn`, and `aws_cloudwatch_log_group.staging.arn`. No `AdministratorAccess`.
- **Encryption at Rest**: Encrypted `gp3` EBS root volume (`encrypted = true`) and encrypted S3 backup bucket (`AES256`, public access blocked).
- **GitHub Actions OIDC (`.github/workflows/deploy-staging.yml`)**: Uses `id-token: write` and `aws-actions/configure-aws-credentials@v4` with no long-lived AWS keys in GitHub Secrets.

---

## 2. Runtime & Application Security Controls

- **Secrets Management**: Secrets retrieved at deploy time into `/etc/techroom/staging.env` (`chmod 0600`, root-owned, outside Git), never printed in logs or Terraform state, and never exposed in `/api/v1/health/ready`.
- **Docker Network Isolation**: All backend services communicate over `internal` bridge network; `api` and `worker` do not mount `/var/run/docker.sock`.
- **Live Cloud Penetration / TLS Scan**: **PENDING / BLOCKED** until EC2 and Route 53 DNS are provisioned with explicit developer approval.
