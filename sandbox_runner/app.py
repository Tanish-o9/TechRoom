import os
import subprocess

from fastapi import FastAPI, Header, HTTPException, status
from pydantic import BaseModel, Field

app = FastAPI(title="TechRoom Isolated Sandbox Runner", docs_url=None, redoc_url=None)

SANDBOX_INTERNAL_TOKEN = os.environ.get("SANDBOX_INTERNAL_TOKEN", "")
SANDBOX_DOCKER_IMAGE = os.environ.get("SANDBOX_DOCKER_IMAGE", "python:3.13-slim")


class ExecuteRequest(BaseModel):
    code: str = Field(min_length=1, max_length=50_000)
    timeout_seconds: int = Field(default=4, ge=1, le=10)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/execute")
def execute_code(
    payload: ExecuteRequest,
    x_sandbox_token: str = Header(default="", alias="X-Sandbox-Token"),
):
    if not SANDBOX_INTERNAL_TOKEN or x_sandbox_token != SANDBOX_INTERNAL_TOKEN:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized sandbox request")

    try:
        proc = subprocess.run(
            [
                "docker", "run", "--rm", "-i",
                "--network", "none",
                "--read-only",
                "--tmpfs", "/tmp:rw,noexec,nosuid,size=16m",
                "--memory", "128m",
                "--cpus", "0.5",
                "--pids-limit", "32",
                "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges:true",
                SANDBOX_DOCKER_IMAGE,
                "python", "-",
            ],
            input=payload.code,
            capture_output=True,
            text=True,
            timeout=payload.timeout_seconds + 2,
        )
        output = proc.stdout if proc.returncode == 0 else (proc.stderr or proc.stdout)
        return {
            "success": proc.returncode == 0,
            "stdout": output or "(Execution completed with no stdout)",
        }
    except subprocess.TimeoutExpired:
        return {"success": False, "stdout": f"Container execution timed out ({payload.timeout_seconds}s limit)."}
    except Exception as exc:
        return {"success": False, "stdout": f"Sandbox runner error: {exc}"}
