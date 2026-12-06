import asyncio
import hashlib
import json
import logging
import time
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


class LLMGateway:
    """Centralized LLM Gateway enforcing budgets, caching, live provider calls, and audit metering."""

    def __init__(self):
        self._cache: dict[str, dict[str, Any]] = {}

    def _cache_key(self, task: str, prompt_version: str, input_text: str) -> str:
        input_hash = hashlib.sha256(input_text.encode("utf-8")).hexdigest()[:16]
        return f"{task}:{prompt_version}:{input_hash}"

    async def execute(
        self,
        task: str,
        system_prompt: str,
        user_prompt: str,
        prompt_version: str = "v1.0",
        model: str | None = None,
    ) -> dict[str, Any]:
        """Execute model call with cache check, metering, and live OpenAI/Gemini routing."""
        start_time = time.perf_counter()
        cache_key = self._cache_key(task, prompt_version, user_prompt)

        if cache_key in self._cache:
            entry = self._cache[cache_key]
            return {
                "result": entry["result"],
                "model": entry["model"],
                "cache_hit": True,
                "tokens_in": 0,
                "tokens_out": 0,
                "cost": 0.0,
                "latency_ms": int((time.perf_counter() - start_time) * 1000),
            }

        target_model = model or (
            settings.LLM_GATEWAY_FAST_MODEL
            if task in ["scope_guard", "spam_check", "classifier"]
            else settings.LLM_GATEWAY_DEFAULT_MODEL
        )

        # Route to live external provider if configured (prefer Gemini for RAG QA when available)
        if task == "rag_qa" and settings.GEMINI_API_KEY:
            result = await self._invoke_gemini(system_prompt, user_prompt, target_model)
        elif settings.OPENAI_API_KEY:
            result = await self._invoke_openai(system_prompt, user_prompt)
        elif settings.GEMINI_API_KEY:
            result = await self._invoke_gemini(system_prompt, user_prompt, target_model)
        else:
            if settings.ENVIRONMENT == "production":
                raise RuntimeError("No LLM API key configured (OPENAI_API_KEY or GEMINI_API_KEY required in production).")
            result = await self._invoke_dev_deterministic(task, user_prompt)

        tokens_in = len(user_prompt.split()) + len(system_prompt.split())
        tokens_out = len(json.dumps(result).split())
        cost = (tokens_in * 0.00000015) + (tokens_out * 0.0000006)
        latency_ms = int((time.perf_counter() - start_time) * 1000)

        self._cache[cache_key] = {"result": result, "model": target_model}

        return {
            "result": result,
            "model": target_model,
            "cache_hit": False,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "cost": round(cost, 6),
            "latency_ms": latency_ms,
        }

    async def _invoke_openai(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                async with httpx.AsyncClient(timeout=20.0) as client:
                    resp = await client.post(
                        "https://api.openai.com/v1/chat/completions",
                        headers={"Authorization": f"Bearer {settings.OPENAI_API_KEY}"},
                        json={
                            "model": "gpt-4o-mini",
                            "response_format": {"type": "json_object"},
                            "messages": [
                                {"role": "system", "content": system_prompt + " Respond with valid JSON."},
                                {"role": "user", "content": user_prompt},
                            ],
                        },
                    )
                    if resp.status_code in (429, 500, 502, 503, 504):
                        raise httpx.HTTPStatusError(
                            f"OpenAI transient status {resp.status_code}",
                            request=resp.request,
                            response=resp,
                        )
                    resp.raise_for_status()
                    content = resp.json()["choices"][0]["message"]["content"]
                    return json.loads(content)
            except (httpx.TimeoutException, httpx.HTTPStatusError, httpx.RequestError) as exc:
                last_exc = exc
                logger.warning("OpenAI LLM attempt %s failed: %s", attempt + 1, exc)
                if attempt < 2:
                    await asyncio.sleep(0.5 * (2**attempt))
        raise RuntimeError(f"OpenAI LLM call failed after retries: {last_exc}") from last_exc

    async def _invoke_gemini(self, system_prompt: str, user_prompt: str, model: str) -> dict[str, Any]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={settings.GEMINI_API_KEY}"
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                async with httpx.AsyncClient(timeout=20.0) as client:
                    resp = await client.post(
                        url,
                        json={
                            "contents": [{"parts": [{"text": f"{system_prompt}\nRespond with JSON.\n\n{user_prompt}"}]}],
                            "generationConfig": {"responseMimeType": "application/json"},
                        },
                    )
                    if resp.status_code in (429, 500, 502, 503, 504):
                        raise httpx.HTTPStatusError(
                            f"Gemini transient status {resp.status_code}",
                            request=resp.request,
                            response=resp,
                        )
                    resp.raise_for_status()
                    text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                    return json.loads(text)
            except (httpx.TimeoutException, httpx.HTTPStatusError, httpx.RequestError) as exc:
                last_exc = exc
                logger.warning("Gemini LLM attempt %s failed: %s", attempt + 1, exc)
                if attempt < 2:
                    await asyncio.sleep(0.5 * (2**attempt))
        raise RuntimeError(f"Gemini LLM call failed after retries: {last_exc}") from last_exc

    async def _invoke_dev_deterministic(self, task: str, user_prompt: str) -> dict[str, Any]:
        """Deterministic dev/test fallback when external AI credentials are not configured."""
        if task == "scope_guard":
            dev_keywords = [
                "python", "docker", "redis", "celery", "api", "database", "rust", "code", "architecture",
                "query", "linux", "ebpf", "kernel", "devops", "network", "react", "typescript", "software",
                "engineering", "distributed", "grpc", "security", "concurrency", "system", "backend", "frontend",
            ]
            has_dev_term = any(k in user_prompt.lower() for k in dev_keywords)
            return {
                "score": 0.95 if has_dev_term else 0.20,
                "decision": "approved" if has_dev_term else "rejected",
                "reason": "Developer technical topics verified." if has_dev_term else "Content lacks software engineering focus.",
            }

        if task == "summary_and_chapters":
            return {
                "tldr": "Architecting resilient distributed task queues with Redis and Celery.",
                "key_takeaways": [
                    "Outbox pattern guarantees reliable at-least-once task dispatching.",
                    "PostgreSQL commits state changes and outbox events in a single transaction.",
                    "Celery workers process events idempotently using provider event logs.",
                ],
                "code_concepts": ["FastAPI", "SQLAlchemy 2.0 Async", "Redis", "Celery", "Outbox Pattern"],
                "chapters": [
                    {"start_time": 0.0, "end_time": 60.0, "title": "Introduction to Distributed Systems", "summary": "System architecture overview."},
                    {"start_time": 60.0, "end_time": 240.0, "title": "Implementing Outbox Pattern", "summary": "Transactional message relay."},
                    {"start_time": 240.0, "end_time": 420.0, "title": "Worker Idempotency & Benchmarks", "summary": "Performance and deduplication."},
                ],
            }

        if task == "rag_qa":
            return {
                "answer": "The outbox pattern ensures reliable queue dispatch by writing events to PostgreSQL before pushing to Celery.",
                "citations": [{"start_time": 60.0, "end_time": 120.0, "text_snippet": "outbox pattern guarantees at-least-once delivery"}],
                "confidence": 0.96,
            }

        if task == "video_quiz":
            return {
                "questions": [
                    {
                        "question": "Which pattern guarantees reliable event dispatch alongside PostgreSQL state updates?",
                        "options": [
                            "Transactional Outbox Pattern",
                            "Unbounded in-memory queues",
                            "Client-side polling without persistence",
                            "Disabling database transactions",
                        ],
                        "correct_index": 0,
                        "explanation": "Writing state and outbox events in one PostgreSQL transaction prevents lost dispatches.",
                        "timestamp_seconds": 60.0,
                    },
                    {
                        "question": "Why should background AI jobs claim an atomic job lock before execution?",
                        "options": [
                            "To increase duplicate vector writes",
                            "To prevent duplicate work and ensure idempotency across workers",
                            "To bypass authentication checks",
                            "To disable retry handling",
                        ],
                        "correct_index": 1,
                        "explanation": "Atomic job claiming prevents multiple workers from processing the same video concurrently.",
                        "timestamp_seconds": 120.0,
                    },
                ]
            }

        return {"output": "Processed task successfully."}


llm_gateway = LLMGateway()
