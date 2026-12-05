# TechRoom — Phase 7 AWS Staging Deployment Guide

---

## 1. AWS Secrets Manager JSON Schema (`techroom/staging/env`)

Populate `techroom/staging/env` out-of-band (never commit to Git or Terraform state):

```json
{
  "TECHROOM_DOMAIN": "staging.<YOUR_DOMAIN>",
  "ENVIRONMENT": "staging",
  "ALLOW_DEV_IN_MEMORY_FALLBACK": "false",
  "POSTGRES_DB": "techroom",
  "POSTGRES_USER": "techroom",
  "POSTGRES_PASSWORD": "<STRONG_POSTGRES_PASSWORD>",
  "SECRET_KEY": "<STRONG_32_PLUS_CHAR_JWT_SECRET>",
  "SANDBOX_INTERNAL_TOKEN": "<STRONG_16_PLUS_CHAR_TOKEN>",
  "VIDEO_PROVIDER": "cloudflare",
  "CLOUDFLARE_STREAM_ACCOUNT_ID": "<CF_ACCOUNT_ID>",
  "CLOUDFLARE_STREAM_API_TOKEN": "<CF_API_TOKEN>",
  "CLOUDFLARE_WEBHOOK_SECRET": "<CF_WEBHOOK_SECRET>",
  "OPENAI_API_KEY": "<OPENAI_KEY>",
  "GEMINI_API_KEY": "<GEMINI_KEY>",
  "QDRANT_API_KEY": "<QDRANT_KEY>",
  "S3_BACKUP_BUCKET": "<TERRAFORM_OUTPUT_BACKUP_BUCKET>",
  "CADDY_ACME_CA": "https://acme-staging-v02.api.letsencrypt.org/directory"
}
```

---

## 2. Step-by-Step Execution Checklist (After Explicit Approval)

1. **Provision AWS Infrastructure** (from a machine with Terraform >= 1.5 and AWS credentials):
   ```bash
   cd infrastructure/aws
   terraform init
   terraform plan -out=staging.tfplan
   terraform apply staging.tfplan
   ```
2. **Register Domain & Create Route 53 `A` Record**:
   Point `staging.<YOUR_DOMAIN>` → `<EC2_ELASTIC_IP>` (see `docs/PHASE_7_DOMAIN_SETUP.md`).
3. **Populate AWS Secrets Manager**:
   Update `techroom/staging/env` with the JSON schema above.
4. **Connect via AWS Systems Manager Session Manager** (no SSH):
   ```bash
   aws ssm start-session --target <EC2_INSTANCE_ID> --region ap-south-1
   ```
5. **Clone Repo & Bootstrap Host**:
   ```bash
   sudo mkdir -p /opt/techroom
   sudo git clone https://github.com/Tanish-o9/TechRoom.git /opt/techroom/app
   sudo bash /opt/techroom/app/scripts/aws/bootstrap_staging.sh
   ```
6. **Deploy Application Stack**:
   ```bash
   sudo bash /opt/techroom/app/scripts/aws/deploy_staging.sh
   ```
7. **Switch to Production ACME & Redeploy**:
   Update `CADDY_ACME_CA` to `https://acme-v02.api.letsencrypt.org/directory` in Secrets Manager and re-run `deploy_staging.sh`.
