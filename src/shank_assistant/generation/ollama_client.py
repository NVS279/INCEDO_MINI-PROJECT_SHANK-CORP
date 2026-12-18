"""Local Ollama adapter (LLMClient). Every request goes through `GuardedTransport`, so even
this loopback call carries an egress ticket and the central policy decides (loopback = allowed).

Ollama is asked for JSON constrained by our schema (`format`), temperature 0, bounded context
and output, `stream=false` (we buffer and verify before anything is shown). `keep_alive`
controls unloading: "0" frees the ~2 GB right after the answer (CLI default).
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any

import httpx

from shank_assistant.core.errors import GenerationCancelled, ProviderError
from shank_assistant.core.resources import ollama_tree_rss_gb
from shank_assistant.generation.llm_client import GenerationRequest, GenerationResult, Usage
from shank_assistant.guardrails.egress import (
    EXTENSION_KEY,
    EgressPolicy,
    EgressRequest,
    GuardedTransport,
)


class OllamaClient:
    name = "ollama"

    def __init__(
        self,
        base_url: str,
        model: str,
        policy: EgressPolicy,
        num_ctx: int = 4096,
        keep_alive: str = "0",
        timeout_s: float = 180.0,
        transport: httpx.BaseTransport | None = None,
        think: bool | None = None,
        num_thread: int | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.host = httpx.URL(self.base_url).host
        self.model = model
        self._num_ctx, self.keep_alive, self._timeout = num_ctx, keep_alive, timeout_s
        self._policy = policy
        self._transport = GuardedTransport(policy, transport)
        self.last_stats: dict[str, Any] = {}
        # Hybrid-thinking models (qwen3): False = non-thinking mode for grounded answers (P7A).
        # None = field not sent (models without a thinking mode).
        self._think = think
        self._num_thread = num_thread

    def generate(
        self, request: GenerationRequest, *, cancel: threading.Event | None = None
    ) -> GenerationResult:
        if cancel is not None and cancel.is_set():
            raise GenerationCancelled("cancelled", provider=self.name)
        body: dict[str, Any] = {
            "model": self.model,
            "stream": False,
            "keep_alive": self.keep_alive,
            "messages": [{"role": m.role.value, "content": m.content} for m in request.messages],
            "options": {
                "temperature": request.temperature,
                "num_ctx": self._num_ctx,
                "num_predict": request.max_tokens,
                "seed": 7,
            },
        }
        if self._think is not None:
            body["think"] = self._think
        if self._num_thread is not None:
            body["options"]["num_thread"] = self._num_thread
        if request.response_schema is not None:
            body["format"] = request.response_schema
        ticket = EgressRequest(
            self.name, request.purpose, tuple(m.classification for m in request.messages)
        )
        t0 = time.perf_counter()
        try:
            with httpx.Client(
                transport=self._transport, timeout=min(self._timeout, request.deadline_s)
            ) as client:
                if cancel is None:
                    resp = client.post(
                        f"{self.base_url}/api/chat", json=body, extensions={EXTENSION_KEY: ticket}
                    )
                    if resp.status_code != 200:
                        raise ProviderError(f"ollama HTTP {resp.status_code}", provider=self.name)
                    data = resp.json()
                else:
                    data = self._stream(
                        client, body, ticket, cancel, min(self._timeout, request.deadline_s)
                    )
        except httpx.TimeoutException as exc:
            raise ProviderError("ollama timeout", provider=self.name, retryable=True) from exc
        except httpx.TransportError as exc:
            raise ProviderError("ollama unreachable", provider=self.name, retryable=True) from exc
        ns = 1e-9
        self.last_stats = {
            "load_s": round(data.get("load_duration", 0) * ns, 3),
            "prompt_eval_s": round(data.get("prompt_eval_duration", 0) * ns, 3),
            "eval_s": round(data.get("eval_duration", 0) * ns, 3),
            "prompt_tokens": data.get("prompt_eval_count"),
            "completion_tokens": data.get("eval_count"),
        }
        return GenerationResult(
            text=str(data.get("message", {}).get("content", "")),
            provider=self.name,
            model=self.model,
            usage=Usage(
                prompt_tokens=data.get("prompt_eval_count"),
                completion_tokens=data.get("eval_count"),
            ),
            latency_ms=(time.perf_counter() - t0) * 1000,
            finish_reason=data.get("done_reason"),
        )

    def _stream(
        self,
        client: httpx.Client,
        body: dict[str, Any],
        ticket: EgressRequest,
        cancel: threading.Event,
        deadline_s: float,
    ) -> dict[str, Any]:
        """P9 cancellation: stream tokens from Ollama but BUFFER them here (nothing is shown
        before verification). On cancel the response is closed, which makes Ollama abort the
        generation: the model is freed within one token once tokens flow (see limitation below)."""
        parts: list[str] = []
        final: dict[str, Any] = {}
        with client.stream(
            "POST", f"{self.base_url}/api/chat", json={**body, "stream": True},
            extensions={EXTENSION_KEY: ticket},
        ) as resp:  # fmt: skip
            if resp.status_code != 200:
                raise ProviderError(f"ollama HTTP {resp.status_code}", provider=self.name)
            # Limitation (measured P9): Ollama sends no headers until it has read the whole prompt
            # (10-60 s on CPU), so a cancel during prompt reading takes effect when the first
            # token arrives; during token generation it takes effect within one token.
            end = time.monotonic() + deadline_s  # total bound; httpx timeouts are per read
            try:
                for line in resp.iter_lines():
                    if cancel.is_set():
                        raise GenerationCancelled("cancelled", provider=self.name)
                    if time.monotonic() > end:
                        raise ProviderError("ollama timeout", provider=self.name, retryable=True)
                    if not line.strip():
                        continue
                    chunk = json.loads(line)
                    parts.append(str(chunk.get("message", {}).get("content", "")))
                    if chunk.get("done"):
                        final = chunk
                        break
            except (httpx.HTTPError, OSError) as exc:
                if cancel.is_set():
                    raise GenerationCancelled("cancelled", provider=self.name) from exc
                raise
        if not final:
            raise ProviderError("ollama stream ended early", provider=self.name, retryable=True)
        return {**final, "message": {"content": "".join(parts)}}

    def resident_gb(self) -> float:
        """RAM the model already occupies inside Ollama (`/api/ps`), 0.0 if not loaded/unknown.

        Used by admission control: a model kept warm (`keep_alive`) is already counted in the
        system's used RAM, so admitting the next request needs only the *additional* memory.
        """
        ticket = EgressRequest(self.name, "status", ())
        try:
            with httpx.Client(transport=self._transport, timeout=5) as client:
                resp = client.get(f"{self.base_url}/api/ps", extensions={EXTENSION_KEY: ticket})
            models = resp.json().get("models", []) if resp.status_code == 200 else []
        except (httpx.HTTPError, ValueError):
            return 0.0
        for m in models:
            if m.get("name") == self.model or m.get("model") == self.model:
                # /api/ps "size" (2.02 GB measured) under-reports what the runner really holds
                # after long prompts (3.5 GB measured in exp_001). Use the larger of the two;
                # measured RSS is only meaningful when Ollama runs on this machine (loopback).
                measured = ollama_tree_rss_gb() if self._policy.is_local(self.host) else 0.0
                return max(float(m.get("size", 0)) / 1024**3, measured)
        return 0.0

    def unload(self) -> None:
        """Ask Ollama to release the model now (keep_alive=0 with an empty prompt)."""
        ticket = EgressRequest(self.name, "unload", ())
        try:
            with httpx.Client(transport=self._transport, timeout=30) as client:
                client.post(
                    f"{self.base_url}/api/generate",
                    json={"model": self.model, "keep_alive": 0},
                    extensions={EXTENSION_KEY: ticket},
                )
        except httpx.HTTPError:
            pass  # best effort; Ollama also unloads on its own keep_alive timer
