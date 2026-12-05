# TechRoom — Security Validation Report

**Date:** 2026-12-05  
**Scope:** Phase 6 Security Audit & Regression Verification

---

## 1. Verified Security Controls

1. **CORS Enforcement (`backend/app/main.py`)**
   - Fixed hardcoded `http://localhost:5173` in Phase 6: non-development environments now strictly parse `settings.ALLOWED_ORIGINS`.
   - Verified via `test_phase6_cors_honors_allowed_origins` (trusted staging origin allowed; untrusted origin denied `Access-Control-Allow-Origin`).

2. **Fail-Closed Token Revocation & Rotation**
   - JWT `jti` claims + Redis revocation checked on access tokens (`401` after logout).
   - Refresh token rotation prevents reuse of prior refresh tokens.
   - Staging overlay (`docker-compose.staging.yml`) sets `ALLOW_DEV_IN_MEMORY_FALLBACK=false`.

3. **Authorization & Private Resource Isolation**
   - Private videos return `403` to non-owners across watch, transcript, and RAG Q&A endpoints.
   - Private Engineering Rooms enforce membership checks (`403`), single-use WS tickets, and immediate revocation rejection (`1008`/`401`/`403`).

4. **Reverse Proxy & Transport Security (`Caddyfile`)**
   - Enforces `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy`.

5. **Sandbox Isolation (`sandbox_runner`)**
   - Blocks dangerous imports (e.g., `import os`), enforces execution timeouts, truncates >16 KB output, and cleans up `techroom-sbx-*` containers (0 leaked containers in CI Run `46690706476`).

6. **Secret Hygiene**
   - No hardcoded API keys or credentials in tracked files; all external keys loaded via environment variables.

---

## 2. Residual Production Hardening Recommendations

- Migrate `sandbox-runner` from mounting `/var/run/docker.sock` to a dedicated VM with **gVisor (`runsc`)** or **Firecracker** before multi-tenant production launch.
- Execute an external OWASP ZAP / TLS scan once the staging host is provisioned behind a real domain.
