import ast
import logging
import subprocess
import sys
import tempfile
import threading
import time

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

MAX_CODE_CHARS = 50_000
MAX_OUTPUT_BYTES = 16_384
_LOCAL_SEMAPHORE = threading.BoundedSemaphore(4)

BLOCKED_MODULES = {
    "os", "subprocess", "sys", "socket", "shutil", "pathlib",
    "ctypes", "importlib", "urllib", "http", "requests", "builtins",
}
BLOCKED_CALLS = {"open", "exec", "eval", "__import__", "compile", "getattr", "globals", "locals"}


def validate_python_sandbox(code: str) -> str | None:
    """Reject dangerous imports and builtins via AST inspection."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return f"SyntaxError: {exc}"
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in BLOCKED_MODULES:
                    return f"Security policy violation: import '{alias.name}' is blocked in sandbox."
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module.split(".")[0] in BLOCKED_MODULES:
                return f"Security policy violation: import from '{node.module}' is blocked in sandbox."
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in BLOCKED_CALLS:
                return f"Security policy violation: builtin '{node.func.id}()' is blocked in sandbox."
    return None


def execute_python_isolated(code: str, timeout_seconds: int = 4) -> dict:
    """
    Execute Python code via the dedicated internal sandbox-runner HTTP service when SANDBOX_MODE=service
    (no Docker socket on API container), or AST-guarded isolated subprocess in local dev/test.
    """
    if len(code) > MAX_CODE_CHARS:
        return {
            "success": False,
            "stdout": f"Code size exceeds maximum sandbox limit ({MAX_CODE_CHARS} characters).",
            "execution_time_ms": 0,
        }

    violation = validate_python_sandbox(code)
    if violation:
        return {"success": False, "stdout": violation, "execution_time_ms": 0}

    if settings.SANDBOX_MODE == "disabled":
        return {
            "success": False,
            "stdout": "Public code sandbox is disabled because gVisor runtime isolation is unavailable.",
            "execution_time_ms": 0,
        }

    start = time.perf_counter()

    if settings.SANDBOX_MODE == "service":
        try:
            with httpx.Client(timeout=timeout_seconds + 3.0) as client:
                resp = client.post(
                    f"{settings.SANDBOX_SERVICE_URL.rstrip('/')}/execute",
                    headers={"X-Sandbox-Token": settings.SANDBOX_INTERNAL_TOKEN},
                    json={"code": code, "timeout_seconds": timeout_seconds},
                )
                if resp.status_code == 429:
                    return {
                        "success": False,
                        "stdout": "Sandbox runner is currently at capacity; please retry shortly.",
                        "execution_time_ms": 0,
                    }
                resp.raise_for_status()
                data = resp.json()
                duration_ms = int((time.perf_counter() - start) * 1000)
                stdout = str(data.get("stdout", ""))[:MAX_OUTPUT_BYTES]
                return {
                    "success": bool(data.get("success", False)),
                    "stdout": stdout,
                    "execution_time_ms": duration_ms,
                }
        except Exception as exc:
            logger.warning("Sandbox service request failed: %s", exc)
            return {"success": False, "stdout": "Sandbox execution service is currently unavailable.", "execution_time_ms": 0}

    # Dev/Test local_ast mode
    if not _LOCAL_SEMAPHORE.acquire(blocking=False):
        return {
            "success": False,
            "stdout": "Sandbox runner is currently at capacity; please retry shortly.",
            "execution_time_ms": 0,
        }
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_path = f"{tmpdir}/snippet.py"
            with open(temp_path, "w", encoding="utf-8") as f:
                f.write(code)
            proc = subprocess.run(
                [sys.executable, temp_path],
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                cwd=tmpdir,
                env={},
            )
        duration_ms = int((time.perf_counter() - start) * 1000)
        output = proc.stdout if proc.returncode == 0 else (proc.stderr or proc.stdout)
        if len(output.encode("utf-8", errors="replace")) > MAX_OUTPUT_BYTES:
            output = f"{output[:MAX_OUTPUT_BYTES]}\n[Output truncated: exceeded {MAX_OUTPUT_BYTES} byte limit]"
            return {"success": False, "stdout": output, "execution_time_ms": duration_ms}
        return {
            "success": proc.returncode == 0,
            "stdout": output or "(Execution completed with no stdout)",
            "execution_time_ms": duration_ms,
        }
    except subprocess.TimeoutExpired:
        return {
            "success": False,
            "stdout": f"Execution timed out (exceeded {timeout_seconds}s sandbox limit).",
            "execution_time_ms": timeout_seconds * 1000,
        }
    except Exception as exc:
        logger.warning("Local sandbox runtime error: %s", exc)
        return {"success": False, "stdout": "Runtime error during sandbox execution.", "execution_time_ms": 0}
    finally:
        _LOCAL_SEMAPHORE.release()
