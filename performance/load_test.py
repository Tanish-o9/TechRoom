"""
Executable async load & stress benchmark for TechRoom API & WebSockets.
Used directly on hosts without k6 installed; outputs measured RPS, p50/p95/p99, and error rate.
"""
import argparse
import asyncio
import json
import math
import statistics
import time
import uuid

import httpx
import websockets


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, math.ceil((pct / 100.0) * len(sorted_vals)) - 1))
    return sorted_vals[idx]


async def _run_http_stage(base_url: str, concurrency: int, duration_sec: float) -> dict:
    latencies_ms: list[float] = []
    health_ms: list[float] = []
    errors = 0
    timeouts = 0
    total = 0
    stop_at = time.perf_counter() + duration_sec

    limits = httpx.Limits(max_connections=concurrency + 20, max_keepalive_connections=concurrency + 10)
    async with httpx.AsyncClient(base_url=base_url, timeout=10.0, limits=limits) as client:
        async def _worker():
            nonlocal errors, timeouts, total
            endpoints = [
                ("/api/v1/health", True),
                ("/api/v1/videos", False),
                ("/api/v1/videos?q=Consensus", False),
            ]
            idx = 0
            while time.perf_counter() < stop_at:
                path, is_health = endpoints[idx % len(endpoints)]
                idx += 1
                t0 = time.perf_counter()
                try:
                    resp = await client.get(path)
                    dt = (time.perf_counter() - t0) * 1000.0
                    total += 1
                    latencies_ms.append(dt)
                    if is_health:
                        health_ms.append(dt)
                    if resp.status_code >= 500 or resp.status_code == 429:
                        errors += 1
                except httpx.TimeoutException:
                    total += 1
                    timeouts += 1
                    errors += 1
                except Exception:
                    total += 1
                    errors += 1

        t_start = time.perf_counter()
        await asyncio.gather(*[_worker() for _ in range(concurrency)])
        elapsed = time.perf_counter() - t_start

    latencies_ms.sort()
    health_ms.sort()
    return {
        "concurrency": concurrency,
        "duration_s": round(elapsed, 2),
        "total_requests": total,
        "rps": round(total / elapsed, 2) if elapsed > 0 else 0.0,
        "errors": errors,
        "error_rate_pct": round((errors / total) * 100.0, 3) if total else 0.0,
        "timeouts": timeouts,
        "timeout_rate_pct": round((timeouts / total) * 100.0, 3) if total else 0.0,
        "p50_ms": round(statistics.median(latencies_ms), 2) if latencies_ms else 0.0,
        "p95_ms": round(_percentile(latencies_ms, 95), 2),
        "p99_ms": round(_percentile(latencies_ms, 99), 2),
        "health_p95_ms": round(_percentile(health_ms, 95), 2),
    }


async def _run_ws_burst(base_url: str, ws_count: int) -> dict:
    uname = f"perf_{uuid.uuid4().hex[:8]}"
    email = f"{uname}@example.com"
    async with httpx.AsyncClient(base_url=base_url, timeout=10.0) as client:
        reg_r = await client.post("/api/v1/auth/register", json={"username": uname, "email": email, "password": "StrongPassword123!"})
        assert reg_r.status_code in (200, 201), f"register failed: {reg_r.status_code} {reg_r.text}"
        log_r = await client.post("/api/v1/auth/login", json={"email": email, "password": "StrongPassword123!"})
        assert log_r.status_code == 200, f"login failed: {log_r.status_code} {log_r.text}"
        tok = log_r.json()["access_token"]
        headers = {"Authorization": f"Bearer {tok}"}
        room_r = await client.post(
            "/api/v1/engineering/rooms",
            json={"title": "Load Room", "topic": "Perf", "visibility": "public"},
            headers=headers,
        )
        assert room_r.status_code == 201, f"create room failed: {room_r.status_code} {room_r.text}"
        room_id = room_r.json()["id"]
        tickets = []
        for _ in range(ws_count):
            r = await client.post(f"/api/v1/engineering/rooms/{room_id}/ws-ticket", headers=headers)
            if r.status_code == 200:
                tickets.append(r.json()["ticket"])

    ws_base = base_url.replace("http://", "ws://").replace("https://", "wss://")
    success = 0
    failed = 0

    async def _connect_one(t: str):
        nonlocal success, failed
        try:
            async with websockets.connect(f"{ws_base}/api/v1/engineering/rooms/{room_id}/ws?ticket={t}", open_timeout=5.0) as ws:
                await asyncio.wait_for(ws.recv(), timeout=5.0)
                success += 1
        except Exception:
            failed += 1

    await asyncio.gather(*[_connect_one(t) for t in tickets])
    return {
        "requested_ws": ws_count,
        "tickets_issued": len(tickets),
        "ws_success": success,
        "ws_failed": failed,
        "ws_success_rate_pct": round((success / max(1, ws_count)) * 100.0, 2),
    }


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--stages", default="25,50,100")
    parser.add_argument("--duration", type=float, default=5.0)
    parser.add_argument("--sustained-concurrency", type=int, default=0)
    parser.add_argument("--sustained-duration", type=float, default=15.0)
    parser.add_argument("--ws-count", type=int, default=25)
    args = parser.parse_args()

    results = {"http_stages": [], "sustained_stage": None, "ws_burst": None}
    for c in [int(x.strip()) for x in args.stages.split(",") if x.strip()]:
        res = await _run_http_stage(args.base_url, c, args.duration)
        results["http_stages"].append(res)
    if args.sustained_concurrency > 0:
        results["sustained_stage"] = await _run_http_stage(
            args.base_url, args.sustained_concurrency, args.sustained_duration
        )
    results["ws_burst"] = await _run_ws_burst(args.base_url, args.ws_count)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
