# TechRoom — Phase 4 End-to-End Testing Report

## 1. Test Coverage & Separation (Mocked vs Local vs Live)

| Workflow | Test Suite | Scope | Mocked vs Live | Status |
| --- | --- | --- | --- | --- |
| **2.1 Authentication** | `test_phase4_auth_complete_lifecycle` (`backend/tests/test_phase4_e2e.py`) | Register, email verification, invalid credentials (401), login, `/me`, unauthorized (401), expired JWT (401), refresh rotation, forgot/reset password, old pw rejected | Local FastAPI + SQLite | **PASSED** |
| **2.2 Video Upload & Publishing** | `test_phase4_video_studio_viewer_and_ai_lifecycle` (`backend/tests/test_phase4_e2e.py`) | Channel creation, unsupported MIME (400), >5 GB rejection (413), unauthorized upload (403), interrupted upload recovery (`idempotency_key`), draft, scheduled publish, metadata edit, mock webhook + duplicate webhook dedup, soft delete | **Mocked VideoProvider** (`VIDEO_PROVIDER=mock`) + Local SQLite | **PASSED** (Live Cloudflare Stream **BLOCKED**: API credentials unset) |
| **2.3 Viewer Workflow** | `test_phase4_video_studio_viewer_and_ai_lifecycle` | Discovery search (`?q=`), playback details, watch history, like, comments, subscribe, playlists (add/remove video) | Local FastAPI + SQLite | **PASSED** (`DELETE` comment & video reporting endpoints not implemented) |
| **2.4 Creator Studio** | `test_phase4_video_studio_viewer_and_ai_lifecycle` | Draft, edit metadata, schedule, publish, ownership auth, soft delete | Local FastAPI + SQLite | **PASSED** |
| **2.5 AI Pipeline** | `test_phase4_video_studio_viewer_and_ai_lifecycle` | Scope check, `POST /ai/process/{video_id}` (duplicate-processing `IntegrityError` discovered & fixed), timestamped `TranscriptChunk`s (`start_time < end_time`), summary, RAG `/ai/ask/{video_id}` | **Deterministic LLMGateway fallback** + static transcript chunks | **PASSED** (Live Whisper/OpenAI/Gemini/Qdrant **BLOCKED**: API keys unset & Qdrant upsert unwired) |
| **Browser E2E (Playwright)** | `tests/e2e/browser_smoke.mjs` | Browser render & zero page errors | Live Vite + Browser | **BLOCKED** (`playwright` npm package / Chromium binary not installed in repo) |

---

## 2. Bugs Discovered & Fixed During E2E
- **`POST /api/v1/ai/process/{video_id}` Duplicate Processing Crash (`IntegrityError`)**: Calling `process_video_ai_assets` after `complete_upload_session` (which already creates a `VideoSummary`) raised an unhandled `sqlite3.IntegrityError: UNIQUE constraint failed: video_summaries.video_id`. Fixed in [ai.py](file:///c:/Users/tanis/Projects/TechRoom/backend/app/api/v1/ai.py) with an idempotency check returning `{"status": "already_processed", "deduplicated": True}`.
