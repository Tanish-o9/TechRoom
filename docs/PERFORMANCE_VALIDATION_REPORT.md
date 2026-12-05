# TechRoom — Performance Validation Report

**Date:** 2026-12-05  
**Source:** Verified GitHub Actions CI Runs (`47506628398`, `47506628342`, `47506628305` on commit `d637b19`, plus `46705190601` on `858151d`)

---

## 1. Benchmark & Load Test Coverage

- **Load Test Harness**: `performance/load_test.py`
- **Concurrency Tiers Executed in CI**: 25, 50, 100, and 200 concurrent virtual users + sustained load phase against live PostgreSQL 16 + Redis 7 + multi-worker FastAPI.
- **Cross-Worker AI Idempotency**: Simultaneous AI processing requests verified to create at most one active/completed processing job per `(video_id, job_type)` across workers.
- **Multi-Worker WebSocket Pub/Sub**: Cross-worker broadcast latency and delivery verified between independent Uvicorn workers (`8001` ↔ `8002`) backed by Redis 7 Pub/Sub.

---

## 2. Local & Staging Observations

- **Frontend Bundle (`vite build`)**:
  - `dist/index.html`: `0.80 kB` (gzip `0.45 kB`)
  - `dist/assets/index-DOjSVMay.css`: `44.38 kB` (gzip `7.54 kB`)
  - `dist/assets/index-DzR7QncV.js`: `373.92 kB` (gzip `98.49 kB`)
- **Live Cloud Staging Latency**: **PENDING / BLOCKED** until deployed to a remote staging server with live Cloudflare Stream, OpenAI, and Gemini API round-trips.
