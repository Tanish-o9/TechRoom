# TechRoom — Phase 7 Live Provider Validation Report

**Date:** 2026-12-05

---

## 1. Provider Status

| Provider | Validation Scope | Status |
| --- | --- | --- |
| **Cloudflare Stream** | Upload session, real video upload, HMAC webhook, playback | **BLOCKED** (Credentials unset locally; AWS staging not provisioned) |
| **OpenAI Whisper** | Real audio transcription & timestamped segments | **BLOCKED** (`OPENAI_API_KEY` unset) |
| **OpenAI Embeddings + Qdrant** | Real embeddings, vector count/metadata, semantic query | **BLOCKED** for OpenAI Embeddings (`OPENAI_API_KEY` unset); Qdrant container verified in CI `46705190601` |
| **Google Gemini LLM** | Grounded RAG answers, timestamp citations, insufficient context | **BLOCKED** (`GEMINI_API_KEY` unset) |

---

## 2. End-to-End Creator/Viewer Acceptance on AWS

- **Status**: **BLOCKED** — Requires live AWS staging host, registered domain (`staging.<YOUR_DOMAIN>`), and real provider credentials in AWS Secrets Manager.
