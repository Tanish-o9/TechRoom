import ast
import subprocess
import sys
import tempfile
import time

import httpx

from app.core.config import settings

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
    violation = validate_python_sandbox(code)
    if violation:
        return {"success": False, "stdout": violation, "execution_time_ms": 0}

    start = time.perf_counter()

    if settings.SANDBOX_MODE == "service":
        try:
            with httpx.Client(timeout=timeout_seconds + 3.0) as client:
                resp = client.post(
                    f"{settings.SANDBOX_SERVICE_URL.rstrip('/')}/execute",
                    headers={"X-Sandbox-Token": settings.SANDBOX_INTERNAL_TOKEN},
                    json={"code": code, "timeout_seconds": timeout_seconds},
                )
                resp.raise_for_status()
                data = resp.json()
                duration_ms = int((time.perf_counter() - start) * 1000)
                return {
                    "success": bool(data.get("success", False)),
                    "stdout": data.get("stdout", ""),
                    "execution_time_ms": duration_ms,
                }
        except Exception as exc:
            return {"success": False, "stdout": f"Sandbox service error: {exc}", "execution_time_ms": 0}

    # Dev/Test local_ast mode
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
        return {"success": False, "stdout": f"Runtime error: {exc}", "execution_time_ms": 0}
