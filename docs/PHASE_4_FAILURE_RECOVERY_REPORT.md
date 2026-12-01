# TechRoom — Phase 4 Failure & Recovery Report

| Failure Scenario | Test / Evidence | Observed Behavior |
| --- | --- | --- |
| **1. Redis Unavailable (WS Tickets)** | `test_sec07_redis_fail_closed_and_atomic_consumption` | Fails closed (`False`) when `ENVIRONMENT=production` or `ALLOW_DEV_IN_MEMORY_FALLBACK=False`, preventing replayable tickets. |
| **2. Redis Pub/Sub Disconnect & Reconnect** | `test_arch01_pubsub_reconnect_shutdown_and_degraded_observability` | Marks `ws_pubsub.mode = "degraded_local_only"` on `/api/v1/health/ready`, logs error, and automatically reconnects with exponential backoff on recovery. |
| **3. Database Unavailable** | `test_phase4_failure_and_recovery_behaviors` | `GET /api/v1/health/ready` returns `503 Service Unavailable` with sanitized `"Database connectivity check failed"` (zero credential/exception leaks). |
| **4. Sandbox Runner Unavailable / Container Error** | `test_phase4_failure_and_recovery_behaviors`, `test_sec08_sandbox_limits_and_cleanup` | Returns controlled `success=False` sanitized message; `Popen` failures/timeouts/overflows kill process and invoke `docker rm -f`. |
| **5. Duplicate Video Webhook** | `test_phase4_video_studio_viewer_and_ai_lifecycle` | `ProviderEvent` deduplicates repeat `event_id` (`{"status": "deduplicated"}`). |
| **6. Interrupted Upload Recovery** | `test_phase4_video_studio_viewer_and_ai_lifecycle` | Repeat `POST /videos/upload-sessions` with matching `idempotency_key` returns existing session (`"deduplicated": true`). |
| **7. Duplicate AI Processing Job** | `test_phase4_video_studio_viewer_and_ai_lifecycle` | Fixed in [ai.py](file:///c:/Users/tanis/Projects/TechRoom/backend/app/api/v1/ai.py); returns `{"status": "already_processed", "deduplicated": true}` instead of crashing with `IntegrityError`. |
| **8. Live API / Celery Worker Crash Recovery** | CI Staging Run `46690706476` | Background processes cleanly terminated/restarted; local Docker daemon unavailable for live container kill testing. |
