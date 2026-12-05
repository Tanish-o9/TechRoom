# TechRoom — Live External Provider Validation Report

**Date:** 2026-12-05  
**Scope:** Cloudflare Stream, OpenAI Whisper, OpenAI Embeddings, Google Gemini LLM, Qdrant

---

## 1. Environment Credential Check

Local environment check confirmed all external SaaS provider secrets are unset (`False`):
- `CLOUDFLARE_STREAM_ACCOUNT_ID`: `False` (unset)
- `CLOUDFLARE_STREAM_API_TOKEN`: `False` (unset)
- `CLOUDFLARE_WEBHOOK_SECRET`: `False` (unset)
- `OPENAI_API_KEY`: `False` (unset)
- `GEMINI_API_KEY`: `False` (unset)

---

## 2. Provider-by-Provider Status

| Provider | Code & Retry/Error Handling | Mocked/Contract Test Status | Live SaaS Validation Status |
| --- | --- | --- | --- |
| **Cloudflare Stream** | Implemented (`upload-sessions`, `tus`/direct upload, HMAC webhook verification, bounded timeouts/retries) | **PASSED** (pytest unit/contract tests) | **BLOCKED** (Credentials unset) |
| **OpenAI Whisper** | Implemented (audio transcription extraction + bounded retries) | **PASSED** (pytest deterministic fallback/mocked tests) | **BLOCKED** (`OPENAI_API_KEY` unset) |
| **OpenAI Embeddings** | Implemented (batch embeddings + deterministic fallback when unset) | **PASSED** (pytest) | **BLOCKED** (`OPENAI_API_KEY` unset) |
| **Google Gemini LLM** | Implemented (`backend/app/services/llm_gateway.py` `_invoke_gemini`, 3-attempt exponential backoff, `rag_qa` prefers Gemini when `GEMINI_API_KEY` set) | **PASSED** (pytest) | **BLOCKED** (`GEMINI_API_KEY` unset) |
| **Qdrant Vector DB** | Implemented (`techroom_transcripts`, deterministic UUIDv5 IDs, video-filtered semantic retrieval, deletion on soft-delete) | **PASSED** | **PASSED in CI** (`46705190601`, `47506628398` against live `qdrant/qdrant:latest`); local Docker daemon stopped |

---

## 3. Policy Compliance

Per TechRoom Phase 6 rules, **no mocked or fallback execution is reported as live SaaS validation**. All 4 external SaaS providers remain **BLOCKED** until real credentials are supplied in a staging `.env`.
