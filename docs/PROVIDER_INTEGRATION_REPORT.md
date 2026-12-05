# TechRoom — Provider Integration Report

| Provider | Configuration Keys | Code & Resilience Status | Mocked/Unit Verified | Live Integration Status |
| --- | --- | --- | --- | --- |
| **Cloudflare Stream** | `CLOUDFLARE_STREAM_ACCOUNT_ID`, `CLOUDFLARE_STREAM_API_TOKEN`, `CLOUDFLARE_WEBHOOK_SECRET` | `CloudflareStreamProvider` + `UploadModal` direct `FormData` upload + HMAC-SHA256 replay-window verification + error/recovery webhook | **PASSED** (`test_phase5_webhook_processing_failure_and_recovery`, `test_cloudflare_hmac_webhook_verification`, `test_phase4_1_*`) | **BLOCKED** (Credentials unset) |
| **OpenAI Whisper & Embeddings** | `OPENAI_API_KEY` | `extract_audio_from_media_url` (`ffmpeg`) + `transcribe_audio_with_whisper` (`400`/`429`/retry) + `generate_embeddings_batch` (`1536` dims) | **PASSED** (`test_phase4_1_ai_job_concurrency_and_rag_pipeline`, `test_phase4_1_audio_extraction_guard_and_ffmpeg`) | **BLOCKED** (API key unset) |
| **Gemini LLM** | `GEMINI_API_KEY` | `LLMGateway._invoke_gemini` with 3-attempt exponential backoff + `rag_qa` preference routing | **PASSED** (`test_phase5_llm_gateway_gemini_rag_routing_and_retry`) | **BLOCKED** (API key unset) |
| **Qdrant Vector DB** | `QDRANT_URL`, `QDRANT_API_KEY` | `QdrantRAGClient` (`ensure_collection`, UUIDv5 upsert, `video_id` filter, vector delete on soft-delete) | **PASSED** | **PASSED** (Live Qdrant container in CI Run `46705190601` & `47506628342`) |
