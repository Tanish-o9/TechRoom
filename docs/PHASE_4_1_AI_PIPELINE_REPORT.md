# TechRoom — Phase 4.1 AI Pipeline Report

## 1. Implemented Architecture ([rag_pipeline.py](file:///c:/Users/tanis/Projects/TechRoom/backend/app/services/rag_pipeline.py), [ai.py](file:///c:/Users/tanis/Projects/TechRoom/backend/app/api/v1/ai.py), [worker.py](file:///c:/Users/tanis/Projects/TechRoom/backend/app/worker.py))
- **Atomic Job Claiming (Concurrency & Idempotency)**: `VideoProcessingJob` enforces `UniqueConstraint("video_id", "job_type", name="uq_video_job_type")` (Alembic `0003_phase4_1_social`). `claim_ai_processing_job()` claims `rag_index` atomically, prevents duplicate execution (`already_processed` / `in_progress`), and allows `failed` jobs to retry cleanly.
- **Whisper Transcription & Dynamic Chunking**: `transcribe_audio_with_whisper()` integrates OpenAI `whisper-1` (`verbose_json`, 60s timeout, bounded exponential backoff on `429`/`5xx`, `400` invalid audio rejection) and derives metadata-based segments in dev/test when `OPENAI_API_KEY` is unset. `normalize_and_chunk_transcript()` splits long segments while preserving `video_id`, `chunk_id`, `start_time`, `end_time`, `text`, and `embedding_model`.
- **Batch Embeddings & Qdrant RAG**: `generate_embeddings_batch()` batches chunk texts (`text-embedding-3-small`, `1536` dims) with dimension validation. `QdrantRAGClient` initializes `techroom_transcripts`, upserts with deterministic UUIDv5 point IDs (`deterministic_point_id`), filters searches by `video_id`, and deletes vectors on video soft-delete.
- **Grounded Citations**: `POST /api/v1/ai/ask/{video_id}` returns `citations` strictly from retrieved chunks (or `citations: []` with insufficient-context message when none exist).

## 2. Mocked vs Live Status
- **Mocked/Unit Verified**: Chunking, Whisper (`400`, empty, `429` retry), Qdrant `ensure_collection`/`upsert`/`search`/`delete`, dimension guards, atomic job claiming, and insufficient-context RAG (`test_phase4_1_ai_job_concurrency_and_rag_pipeline`, `test_ai_enrichment_and_rag`).
- **Live External Providers (Whisper / OpenAI / Gemini / Qdrant)**: **BLOCKED** locally (`OPENAI_API_KEY` / `GEMINI_API_KEY` unset; Docker Desktop off for local Qdrant).
