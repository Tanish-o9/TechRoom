# TechRoom — Real-World Product Acceptance Report

**Date:** 2026-12-05  
**Final Assessment:** `PRODUCT NEEDS FIXES` (Staging-ready for core platform/DB/Redis/Qdrant/Sandbox; external media & AI provider keys required before production launch)

---

## 1. Environment & Synthetic Test Accounts
- **Local Acceptance Stack**: FastAPI (`uvicorn` on `127.0.0.1:8000`) + Vite React (`127.0.0.1:5173`) + Playwright Chromium (`159.0.8154.6`) + SQLite (`techroom.db`).
- **Live Infrastructure CI Stack**: GitHub Actions `ubuntu-latest`, PostgreSQL 16 (`postgres:16-alpine`), Redis 7 (`redis:7-alpine`), Qdrant (`qdrant/qdrant:latest`), Docker `sandbox-runner` (`python:3.13-slim`), 2–4 Uvicorn workers, Celery worker (Runs [46705190601](https://github.com/Tanish-o9/TechRoom/actions/runs/46705190601), [46705190875](https://github.com/Tanish-o9/TechRoom/actions/runs/46705190875), [46705190855](https://github.com/Tanish-o9/TechRoom/actions/runs/46705190855)).
- **Synthetic Accounts Used**: `dev1_mxa7t3n1mmns` (creator), `dev2_mxa7t3n1mmns` (viewer).

---

## 2. What Genuinely Works
- **Auth & Session Security**: Browser signup, invalid input validation (`422`/`409`/`400`), profile editing + refresh persistence, server-side logout token revocation (`POST /api/v1/auth/logout` -> `401` on subsequent requests), and refresh token rotation.
- **Creator Studio & Viewer Experience**: Channel creation, upload session validation (`400`/`403`/`413`), metadata editing, publishing, Explore search, WatchView playback/like, timestamped comments, author comment deletion (`DELETE /api/v1/comments/{id}`), and duplicate-protected video reporting (`POST /api/v1/videos/{id}/report`).
- **Engineering Rooms & Sandbox**: Public/private room authorization, membership revocation, moderator->owner escalation prevention, Redis Pub/Sub cross-worker fanout (verified live in CI), and isolated Docker `sandbox-runner` execution/cleanup (verified live in CI).

---

## 3. Partially Working, Blocked, & Not Implemented
- **Partially Working / Blocked by Missing Secrets**:
  - **Cloudflare Stream**: Code & HMAC verification pass; live TUS/direct upload & transcode **BLOCKED** (`CLOUDFLARE_STREAM_ACCOUNT_ID`, `CLOUDFLARE_STREAM_API_TOKEN`, `CLOUDFLARE_WEBHOOK_SECRET` unset).
  - **Whisper / OpenAI / Gemini**: `ffmpeg` audio extraction, Whisper retry/backoff, batch embeddings, and Qdrant RAG client pass unit + live Qdrant CI checks (`46705190601`), but live Whisper/OpenAI/Gemini inference is **BLOCKED** (`OPENAI_API_KEY`, `GEMINI_API_KEY` unset).
- **Not Implemented**: AI Quiz generation, Personalized ML recommendations, live WebRTC voice/video media streaming inside Engineering Rooms.

---

## 4.UX & Data Persistence Findings
- **UX Issue Observed**: After signup in `AuthModal`, the modal transitions to the email-verification view and stays open over the page until the user manually clicks close (`X`). Auto-closing or offering a clear `"Continue to App"` CTA would improve onboarding flow.
- **DB Persistence Verified**: `testing/real_world_acceptance/db_verification.json` confirms persisted rows across `users`, `channels`, `videos`, `video_reports`, `comments` (`is_deleted=1`), `transcript_chunks`, `video_processing_jobs`, and `audit_logs`.

---

## 5. Evidence Artifacts
- Playwright acceptance suite: [real_world_acceptance.spec.ts](file:///c:/Users/tanis/Projects/TechRoom/frontend/e2e/real_world_acceptance.spec.ts) (`1 passed (23.0s)`)
- Redacted journey & DB evidence: [journey_evidence.json](file:///c:/Users/tanis/Projects/TechRoom/testing/real_world_acceptance/journey_evidence.json), [db_verification.json](file:///c:/Users/tanis/Projects/TechRoom/testing/real_world_acceptance/db_verification.json)
- Screenshots (`testing/real_world_acceptance/screenshots/`): `01_home_discovery.png` through `06_engineering_rooms.png`.

---

## 6. Prioritized Next Fixes
1. **P0**: Configure `CLOUDFLARE_STREAM_*`, `OPENAI_API_KEY`, and `GEMINI_API_KEY` in GitHub Actions Secrets and run [phase-4-1-live-validation.yml](file:///c:/Users/tanis/Projects/TechRoom/.github/workflows/phase-4-1-live-validation.yml).
2. **P1**: Deploy `sandbox-runner` with [docker-compose.gvisor.yml](file:///c:/Users/tanis/Projects/TechRoom/docker-compose.gvisor.yml) (`runsc`) on an isolated node.
3. **P2**: Add a `"Continue"` button / auto-dismiss option in `AuthModal` after registration.
