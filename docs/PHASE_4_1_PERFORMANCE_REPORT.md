# TechRoom — Phase 4.1 Performance Report

## 1. Local Baseline vs Multi-Worker PostgreSQL 16 Benchmark
- **Local Single-Worker SQLite Baseline** (`performance/load_test.py` against `127.0.0.1:8009`):
  - 25 concurrent users: `65.61 RPS`, `0.0%` errors, `p50=224.71 ms`, `p95=1098.55 ms`, `p99=1620.91 ms`.
  - 50 concurrent users: `45.29 RPS`, `0.0%` errors, `p50=725.24 ms`, `p95=2942.32 ms`, `p99=4413.38 ms`.
  - 100 concurrent users: `43.99 RPS`, `0.0%` errors, `p50=1413.60 ms`, `p95=5269.19 ms`, `p99=5617.26 ms`.
  - 50 concurrent WebSockets: `50/50` (`100.0%` success).
- **PostgreSQL 16 + Redis 7 + 4 Uvicorn Workers Benchmark**:
  - **BLOCKED locally** (Docker Desktop daemon not running on Windows dev host).
  - Configured for on-demand execution in [.github/workflows/performance-smoke.yml](file:///c:/Users/tanis/Projects/TechRoom/.github/workflows/performance-smoke.yml) (`postgres:16-alpine`, `redis:7-alpine`, `uvicorn --workers 4`, `performance/load_test.py`).
