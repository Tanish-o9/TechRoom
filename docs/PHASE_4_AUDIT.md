# TechRoom — Phase 4 Codebase Audit & Testing Plan

**Audit Date:** 2026-12-01  
**Baseline Commit:** `b801b38` (with `51ecb77` staging report)  

---

## 1. Existing Working Features (Verified in Code)

| Area | Implemented Components |
| --- | --- |
| **Authentication & Profiles** | `POST /auth/register`, `/verify-email`, `/resend-verification`, `/forgot-password`, `/reset-password`, `/login`, `/refresh`, `GET /me`, `GET/PUT /profile`, `POST /profile/avatar` (5 MB + MIME allowlist). |
| **Channels & Playlists** | `GET /channels/check-handle/{handle}`, `GET /channels/me`, `POST /channels`, `PUT /channels/{id}`, `POST /channels/{id}/subscribe`, `GET /channels/{handle}`, `POST/GET /playlists`, add/remove video in playlist. |
| **Videos & Studio** | `POST /videos/upload-sessions` (MIME + 5 GB limit + `idempotency_key` + duplicate hash/fingerprint signals), `/upload-sessions/{id}/complete`, `GET /videos/studio/my-videos`, `PATCH /videos/{id}`, `DELETE /videos/{id}` (soft delete), `POST /videos/webhook` (Cloudflare HMAC + Mock signature), discovery, trending, search, saved, history, liked, comments (POST/GET), like. |
| **AI & Scope Guard** | `POST /ai/scope-check`, `POST /ai/process/{video_id}`, `GET /ai/summary/{video_id}`, `GET /ai/transcript/{video_id}`, `POST /ai/ask/{video_id}` (private video auth + prompt fencing), `LLMGateway` (OpenAI/Gemini + deterministic dev fallback + `LLMCall` cost/token tracking). |
| **Engineering & Sandbox** | Missions, Challenges + AST/isolated code evaluation, Project Genome, Engineering Rooms + WebSocket (`WS_1008_POLICY_VIOLATION`, single-use Redis `SET NX EX` tickets, DB `User.is_active` + `EngineeringRoomMember` role enforcement, Redis Pub/Sub multi-worker fanout), `sandbox-runner` (`16 KB` output cap, `BoundedSemaphore(4)`, `docker rm -f` cleanup). |
| **CI/CD & Staging** | `.github/workflows/ci.yml` (`ruff`, `pytest`, `npm run build`), `.github/workflows/staging-validation.yml` (PostgreSQL 16, Redis 7, Qdrant, 2 API workers, Celery, `sandbox-runner`, `scripts/staging_validate.py`). |

---

## 2. Incomplete Features & Broken/Stubbed Integrations

| Gap | Observed Evidence | Impact |
| --- | --- | --- |
| **No Server-Side Logout / Refresh Revocation** | `backend/app/api/v1/auth.py` has `/login` and `/refresh`, but no `/logout` endpoint or refresh-token revocation store. | Tokens remain valid until expiry on logout unless user `is_active` is disabled. |
| **Missing Comment Deletion & Video Reporting** | `backend/app/api/v1/videos.py` has `POST/GET /{video_id}/comments` but no `DELETE` comment endpoint and no `/report` endpoint. | Viewer moderation/reporting flows cannot be executed via API. |
| **No Scheduled Publishing** | `Video` model and `PATCH /videos/{id}` have `visibility`/`status` (`uploading`, `processing`, `ready`, `published`, etc.) but no `scheduled_publish_at` field. | Scheduled publishing is not implemented. |
| **AI Pipeline Uses Hardcoded Chunks & Unwired Qdrant** | `backend/app/api/v1/ai.py` `process_video_ai_assets` inserts 3 static `TranscriptChunk` rows instead of running audio extraction + Whisper; no Qdrant vector upsert/search is wired in `ai.py` or `worker.py`. | Live Whisper transcription and Qdrant semantic vector retrieval are not yet connected; external LLM calls fall back to deterministic output when API keys are absent. |
| **External Credentials Absent Locally** | `CLOUDFLARE_STREAM_*`, `OPENAI_API_KEY`, `GEMINI_API_KEY` are unset on local host; Docker Desktop is not running locally. | Live Cloudflare Stream, Whisper, OpenAI/Gemini, and local Docker container tests are **BLOCKED** locally. |

---

## 3. Missing Tests & Tooling Gaps

- **E2E Browser Tests**: `frontend/package.json` has no `@playwright/test` script yet; `npx playwright` (`1.65.1`) is available.
- **Complete E2E Auth + Video + AI + Security Regression**: Existing tests cover individual slices (`35` pytest tests passing) but lack dedicated coverage for:
  - Password reset + email verification + expired access token + refresh rotation
  - Duplicate webhook idempotency, interrupted upload recovery (`idempotency_key`), invalid file/format rejection
  - AI duplicate processing / private video RAG / timestamp citation checks
  - Path traversal, SQL injection payloads, IDOR on `PATCH/DELETE /videos/{id}` & `/studio/my-videos` & `/playlists/{id}`
- **Performance & Failure Recovery**: No `performance/` load-test suite or failure-recovery suite (`Redis down`, `DB down`, `worker crash`, `sandbox down`, `duplicate webhook`) exists yet. `k6` is not installed locally, so both `performance/k6_load.js` and an executable Python async benchmark (`performance/load_test.py`) are needed.

---

## 4. Recommended Testing Strategy

1. **Backend E2E, Video, AI, Security & Failure-Recovery (`pytest`)**: Expand `backend/tests/` (`test_phase4_e2e.py`, `test_phase4_security.py`, `test_phase4_recovery.py`) using real SQLite/PostgreSQL transactions, FastAPI `TestClient`, and explicit mocked vs live separation.
2. **Frontend Browser E2E (`Playwright`)**: Add `tests/e2e/` browser smoke test against running Vite + FastAPI servers (or skip/mark blocked cleanly if browsers aren't installed).
3. **Performance & Stress (`performance/`)**: Provide `performance/k6_load.js` + execute `performance/load_test.py` against a live local multi-worker Uvicorn process to measure real RPS, p50/p95/p99 latency, error rate, and WebSocket concurrency.
4. **CI/CD Extension**: Extend `.github/workflows/ci.yml` and add a manual/scheduled performance smoke workflow without breaking `staging-validation.yml`.
