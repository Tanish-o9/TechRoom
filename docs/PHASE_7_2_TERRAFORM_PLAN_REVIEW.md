# TechRoom — Phase 7.2 Terraform Plan Review

**Date:** 2026-12-05  
**Status:** **BLOCKED (Awaiting GATE A, GATE B, AWS `aws login`, and Terraform CLI >= 1.10)**

---

## 1. Planned Resources (Static Review)

- **Networking (`network.tf`)**: `aws_vpc.staging` (`10.70.0.0/16`), `aws_subnet.public` (`10.70.1.0/24`), `aws_internet_gateway.staging`, `aws_route_table.public`, `aws_route_table_association.public`, `aws_security_group.staging_web` (TCP `80`/`443` only).
- **Compute (`compute.tf`)**: `aws_instance.staging` (`m6i.xlarge`, 4 vCPU / 16 GB RAM, Ubuntu 24.04 LTS, `120 GB` encrypted `gp3` EBS, IMDSv2 `http_tokens = "required"`, `http_put_response_hop_limit = 1`), `aws_eip.staging`.
- **Storage & Secrets (`storage_and_secrets.tf`)**: `aws_s3_bucket.backups` (AES256, versioning, public access block, TLS-only policy, `prevent_destroy = true`), `aws_secretsmanager_secret.staging` (`prevent_destroy = true`), `aws_cloudwatch_log_group.staging`.
- **IAM & OIDC (`iam.tf`)**: `aws_iam_role.staging_ec2`, `aws_iam_instance_profile.staging_ec2`, `AmazonSSMManagedInstanceCore`, `aws_iam_role_policy.staging_least_privilege`, optional `aws_iam_openid_connect_provider.github` + `aws_iam_role.github_deploy` (`repo:${var.github_repo}:environment:staging`).

---

## 2. Live `terraform plan` Output

- **NOT EXECUTED**: `terraform` CLI is not installed on this Windows host and AWS session is expired. Run `terraform plan -out=staging.tfplan` after GATE B approval and inspect for zero unexpected destroy/replace actions before `terraform apply`.
