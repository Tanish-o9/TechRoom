# TechRoom — Phase 7 Domain & Route 53 DNS Setup

**Target Hostname:** `staging.<YOUR_DOMAIN>`  
**Registration Status:** **NOT REGISTERED** (Domain not purchased per Phase 7 constraints)

---

## 1. Manual Domain Registration (Route 53)

1. Open **AWS Console → Route 53 → Registered domains → Register domains**.
2. Search for and register your chosen domain (e.g., `<YOUR_DOMAIN>`), completing ICANN contact & verification steps.
3. Route 53 automatically creates a Public Hosted Zone for `<YOUR_DOMAIN>`.

---

## 2. Required DNS Record

After `terraform apply` provisions the EC2 Elastic IP (`elastic_ip` output):

| Record Name | Type | Routing Policy | Value | TTL |
| --- | --- | --- | --- | --- |
| `staging.<YOUR_DOMAIN>` | `A` | Simple | `<EC2_ELASTIC_IP>` | `300` |

Set in AWS Secrets Manager (`techroom/staging/env`):

```text
TECHROOM_DOMAIN=staging.<YOUR_DOMAIN>
```

---

## 3. Pre-HTTPS DNS Verification Checklist

Run from any external machine or the EC2 instance via SSM before requesting production Let's Encrypt certificates:

```bash
dig +short A staging.<YOUR_DOMAIN>
# Expected output: <EC2_ELASTIC_IP>

getent ahosts staging.<YOUR_DOMAIN>
```

During initial TLS testing, set `CADDY_ACME_CA=https://acme-staging-v02.api.letsencrypt.org/directory` in `/etc/techroom/staging.env` so Caddy validates HTTP-01/TLS-ALPN-01 against Let's Encrypt staging before switching to production ACME.
