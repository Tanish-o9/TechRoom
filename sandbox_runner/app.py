import hmac
import logging
import os
import subprocess
import threading
import uuid

from fastapi import FastAPI, Header, HTTPException, status
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)
app = FastAPI(title="TechRoom Isolated Sandbox Runner", docs_url=None, redoc_url=None)

SANDBOX_INTERNAL_TOKEN = os.environ.get("SANDBOX_INTERNAL_TOKEN", "")
SANDBOX_DOCKER_IMAGE = os.environ.get("SANDBOX_DOCKER_IMAGE", "python:3.13-slim")
SANDBOX_DOCKER_RUNTIME = os.environ.get("SANDBOX_DOCKER_RUNTIME", "")  # e.g. "runsc" for gVisor
ALLOWED_SANDBOX_IMAGES = {"python:3.13-slim", "python:3.12-slim"}
MAX_OUTPUT_BYTES = 16_384
MAX_CONCURRENT_EXECUTIONS = 4
_EXECUTION_SEMAPHORE = threading.BoundedSemaphore(MAX_CONCURRENT_EXECUTIONS)


class ExecuteRequest(BaseModel):
    code: str = Field(min_length=1, max_length=50_000)
    timeout_seconds: int = Field(default=4, ge=1, le=10)


@app.get("/health")
def health():
    return {"status": "ok"}


def _force_remove_container(container_name: str) -> None:
    """Best-effort forced cleanup of a timed-out or runaway sandbox container."""
    try:
        subprocess.run(
            ["docker", "rm", "-f", container_name],
            capture_output=True,
            timeout=3,
        )
    except Exception:
        pass


def _run_bounded_docker(code: str, timeout_seconds: int) -> dict:
    """Run untrusted Python inside an ephemeral Docker container with bounded output and cleanup."""
    container_name = f"techroom-sbx-{uuid.uuid4().hex[:12]}"
    cmd = [
        "docker", "run", "--rm", "-i",
        "--name", container_name,
        "--user", "65534:65534",
        "--network", "none",
        "--read-only",
        "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=16m",
        "--memory", "128m",
        "--cpus", "0.5",
        "--pids-limit", "32",
        "--ulimit", "fsize=1048576:1048576",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges:true",
        *(["--runtime", SANDBOX_DOCKER_RUNTIME] if SANDBOX_DOCKER_RUNTIME else []),
        SANDBOX_DOCKER_IMAGE,
        "python", "-",
    ]

    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except Exception as exc:
        logger.error("Failed to start sandbox container: %s", exc)
        return {"success": False, "stdout": "Sandbox runtime is currently unavailable."}

    stdout_chunks: list[bytes] = []
    stderr_chunks: list[bytes] = []
    total_bytes = 0
    byte_lock = threading.Lock()
    overflow_event = threading.Event()

    def _drain_stream(stream, target: list[bytes]) -> None:
        nonlocal total_bytes
        if stream is None:
            return
        try:
            while True:
                chunk = stream.read(2048)
                if not chunk:
                    break
                with byte_lock:
                    remaining = MAX_OUTPUT_BYTES - total_bytes
                    if remaining <= 0:
                        overflow_event.set()
                        try:
                            proc.kill()
                        except Exception:
                            pass
                        break
                    if len(chunk) > remaining:
                        target.append(chunk[:remaining])
                        total_bytes += remaining
                        overflow_event.set()
                        try:
                            proc.kill()
                        except Exception:
                            pass
                        break
                    target.append(chunk)
                    total_bytes += len(chunk)
        except Exception:
            pass
        finally:
            try:
                stream.close()
            except Exception:
                pass

    t_out = threading.Thread(target=_drain_stream, args=(proc.stdout, stdout_chunks), daemon=True)
    t_err = threading.Thread(target=_drain_stream, args=(proc.stderr, stderr_chunks), daemon=True)
    t_out.start()
    t_err.start()

    try:
        if proc.stdin is not None:
            try:
                proc.stdin.write(code.encode("utf-8"))
                proc.stdin.close()
            except OSError:
                pass

        proc.wait(timeout=timeout_seconds + 2)
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
        except Exception:
            pass
        _force_remove_container(container_name)
        t_out.join(timeout=1.0)
        t_err.join(timeout=1.0)
        return {"success": False, "stdout": f"Container execution timed out ({timeout_seconds}s limit)."}
    except Exception as exc:
        try:
            proc.kill()
        except Exception:
            pass
        _force_remove_container(container_name)
        logger.error("Unexpected sandbox execution error: %s", exc)
        return {"success": False, "stdout": "Sandbox execution failed due to an internal error."}

    t_out.join(timeout=1.0)
    t_err.join(timeout=1.0)

    if overflow_event.is_set():
        _force_remove_container(container_name)
        partial = (b"".join(stdout_chunks) or b"".join(stderr_chunks)).decode("utf-8", errors="replace")
        return {
            "success": False,
            "stdout": f"{partial}\n[Output truncated: exceeded {MAX_OUTPUT_BYTES} byte limit]",
        }

    stdout_text = b"".join(stdout_chunks).decode("utf-8", errors="replace")
    stderr_text = b"".join(stderr_chunks).decode("utf-8", errors="replace")
    output = stdout_text if proc.returncode == 0 else (stderr_text or stdout_text)
    return {
        "success": proc.returncode == 0,
        "stdout": output or "(Execution completed with no stdout)",
    }


@app.post("/execute")
def execute_code(
    payload: ExecuteRequest,
    x_sandbox_token: str = Header(default="", alias="X-Sandbox-Token"),
):
    if not SANDBOX_INTERNAL_TOKEN or not hmac.compare_digest(x_sandbox_token, SANDBOX_INTERNAL_TOKEN):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized sandbox request")

    if SANDBOX_DOCKER_IMAGE not in ALLOWED_SANDBOX_IMAGES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Disallowed sandbox container image")

    if not _EXECUTION_SEMAPHORE.acquire(blocking=False):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Sandbox runner is at capacity; please retry shortly.",
        )

    try:
        return _run_bounded_docker(payload.code, payload.timeout_seconds)
    finally:
        _EXECUTION_SEMAPHORE.release()
