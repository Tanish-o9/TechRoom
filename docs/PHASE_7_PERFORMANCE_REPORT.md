# TechRoom — Phase 7 Performance & Capacity Report

**Date:** 2026-12-05

---

## 1. Target AWS Staging Sizing (`infrastructure/aws/variables.tf`)

- **Compute**: `m6i.xlarge` (4 vCPU, 16 GB RAM, Intel Xeon Ice Lake sustained non-burstable compute, EBS-optimized).
- **Storage**: `120 GB` encrypted `gp3` EBS volume (configurable `100–500 GB`).
- **Concurrency**: 4 `uvicorn` API workers + 4 Celery worker concurrency slots.

---

## 2. Live AWS Staging Latency & Throughput

- **AWS Staging Load Test**: **BLOCKED / NOT EXECUTED** (AWS resources not provisioned per approval gate).
- **Prior Verified CI Benchmarks**: 25, 50, 100, and 200 concurrent virtual users + sustained load phase passed in CI Run `47506628398` (PostgreSQL 16 + Redis 7 + multi-worker FastAPI).
