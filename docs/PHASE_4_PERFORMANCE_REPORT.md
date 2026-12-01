# TechRoom — Phase 4 Performance & Load Testing Report

**Tool Used:** [performance/load_test.py](file:///c:/Users/tanis/Projects/TechRoom/performance/load_test.py) (`httpx.AsyncClient` + `websockets`; [performance/k6_load.js](file:///c:/Users/tanis/Projects/TechRoom/performance/k6_load.js) also provided for k6 environments — `k6` binary not installed locally).  
**Target Environment:** Single local `uvicorn app.main:app` worker (`127.0.0.1:8009`) backed by SQLite (`aiosqlite`) on Windows 11.

---

## 1. Measured HTTP Load Results (`25 -> 50 -> 100` Concurrency)

| Concurrency | Duration (s) | Total Requests | RPS | Error Rate | p50 (ms) | p95 (ms) | p99 (ms) | Health p95 (ms) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **25** | 4.47 | 293 | 65.61 | 0.0% | 224.71 | 1098.55 | 1620.91 | 975.10 |
| **50** | 5.26 | 238 | 45.29 | 0.0% | 725.24 | 2942.32 | 4413.38 | 2198.30 |
| **100** | 6.16 | 271 | 43.99 | 0.0% | 1413.60 | 5269.19 | 5617.26 | 1504.21 |

---

## 2. Measured WebSocket Concurrency Burst

| Requested WS | Tickets Issued | WS Connected | WS Failed | Success Rate |
| ---: | ---: | ---: | ---: | ---: |
| **50** | 50 | 50 | 0 | **100.0%** |

---

## 3. Bottleneck Analysis vs Initial Targets

- **Targets Met**: Error rate `0.0%` (`< 1%` target) and WebSocket success `100.0%` (`> 99%` target).
- **Targets Missed on Local Dev Stack**: `p95` (`1098.55–5269.19 ms` vs `< 500 ms` target), `p99` (`1620.91–5617.26 ms` vs `< 1000 ms` target), and `health p95` (`975.10–2198.30 ms` vs `< 200 ms` target).
- **First Identified Bottleneck**: Single-worker Uvicorn process + `aiosqlite` serialization on Windows saturates the event loop above ~25 concurrent connections, causing latency to scale linearly while RPS plateaus at ~44–65 req/s.
- **Recommended Verification**: Run `.github/workflows/performance-smoke.yml` against `4` Uvicorn workers + PostgreSQL 16 connection pool (`DB_POOL_SIZE=20`, `DB_MAX_OVERFLOW=10`) + Redis 7 to establish multi-worker production baselines.
