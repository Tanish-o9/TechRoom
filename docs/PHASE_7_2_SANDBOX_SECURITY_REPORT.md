# TechRoom — Phase 7.2 Sandbox Security Report

**Date:** 2026-12-05  
**Status:** **FAIL-CLOSED HARDENED IN CODE (Live gVisor Runtime Verification Pending EC2 Provisioning)**

---

## 1. Risk Addressed

In `docker-compose.prod.yml`, `sandbox-runner` mounts `/var/run/docker.sock` unless paired with `docker-compose.gvisor.yml` (`SANDBOX_DOCKER_RUNTIME=runsc`).

---

## 2. Implemented Controls

1. **Fail-Closed Runtime Check (`scripts/aws/deploy_staging.sh`)**:
   - Checks `docker info --format '{{.Runtimes}}' | grep -qw runsc`.
   - If `runsc` is present, merges `-f docker-compose.gvisor.yml`.
   - If `runsc` is absent, sets `SANDBOX_MODE=disabled` instead of exposing an unrestricted Docker socket.
2. **Backend Guard (`backend/app/services/sandbox_runner.py`)**:
   - `SANDBOX_MODE=disabled` immediately rejects sandbox execution with a safe message.
3. **Ephemeral Container Isolation (`sandbox_runner/app.py`)**:
   - `--network none` (blocks `169.254.169.254`, PostgreSQL, Redis, Qdrant, and external network), `--user 65534:65534`, `--read-only`, `--tmpfs /tmp:rw,noexec,nosuid,nodev,size=16m`, `--memory 128m`, `--cpus 0.5`, `--pids-limit 32`, `--cap-drop ALL`, `--security-opt no-new-privileges:true`, and no Docker socket mount inside sandbox containers.
4. **Host IMDSv2 Hop Limit (`infrastructure/aws/compute.tf`)**:
   - `http_tokens = "required"` and `http_put_response_hop_limit = 1` prevent bridged containers from reaching EC2 instance metadata.
