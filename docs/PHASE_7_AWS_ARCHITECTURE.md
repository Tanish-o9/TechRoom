# TechRoom — Phase 7 AWS Staging Architecture

**Region:** `ap-south-1` (Mumbai)  
**IaC Directory:** `infrastructure/aws/`  
**Deployment Model:** Single-node AWS EC2 + Docker Compose + Caddy + Route 53 (no Kubernetes/EKS)

---

## 1. Terraform Resources Defined

| File | Resources | Purpose |
| --- | --- | --- |
| `versions.tf` | `terraform`, `aws` provider | Pins Terraform `>= 1.5.0`, AWS provider `~> 5.0`, default tags |
| `variables.tf` | Input variables | Configurable region (`ap-south-1`), `m6i.xlarge`, `120 GB` gp3 EBS, retention |
| `network.tf` | `aws_vpc.staging`, `aws_subnet.public`, `aws_internet_gateway.staging`, `aws_route_table.public`, `aws_route_table_association.public`, `aws_security_group.staging_web` | Isolated VPC (`10.70.0.0/16`), public HTTP/HTTPS ingress only (`80`, `443`), no SSH or internal DB/API ports |
| `compute.tf` | `data.aws_ami.ubuntu_24_04`, `aws_instance.staging`, `aws_eip.staging` | Ubuntu 24.04 LTS, `m6i.xlarge` (4 vCPU, 16 GB RAM, sustained compute), IMDSv2 required, encrypted `gp3` EBS (`120 GB`), Elastic IP |
| `storage_and_secrets.tf` | `aws_s3_bucket.backups` (+ public access block, versioning, AES256 SSE, lifecycle), `aws_secretsmanager_secret.staging`, `aws_cloudwatch_log_group.staging` | Encrypted S3 backup bucket, Secrets Manager secret (`techroom/staging/env`), CloudWatch Log Group (`/techroom/staging/app`) |
| `iam.tf` | `aws_iam_role.staging_ec2`, `aws_iam_instance_profile.staging_ec2`, `AmazonSSMManagedInstanceCore`, `aws_iam_role_policy.staging_least_privilege`, optional `aws_iam_openid_connect_provider.github` + `aws_iam_role.github_deploy` | Least-privilege EC2 role (SSM + scoped Secret + scoped S3 + scoped CW Logs); optional GitHub OIDC deploy role |
| `outputs.tf` | Outputs | `ec2_instance_id`, `elastic_ip`, `secrets_manager_arn`, `backup_s3_bucket`, `cloudwatch_log_group`, `github_deploy_role_arn` |

---

## 2. Provisioning Status

- **Terraform Provisioned:** **NO** — Terraform was **not** executed (`terraform apply` intentionally withheld per Phase 7 approval rules; Terraform CLI is also not installed on the local Windows host).
