"""Hosted provider adapters (Phase 6): Gemini, Groq, OpenRouter. Zero-cost, egress-gated.

Every request goes through `GuardedTransport`, which refuses any request without an egress
ticket and re-applies `EgressPolicy` (classification, provider eligibility, registered host,
PII/secret scan) before a byte leaves the machine. Keys are `SecretStr` from the environment and
are placed only in the provider's own auth header; error messages never include them.

Zero cost: each adapter refuses a model outside the provider's configured allowlist, and the
OpenRouter adapter refuses any model id that does not end in ":free" (free variants are routed
only to free endpoints; there is no paid fallback because no paid model id is ever sent).
Bounded retry: one retry on 429/5xx, honouring Retry-After up to `max_backoff_s`.
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any

import httpx
from pydantic import SecretStr

from shank_assistant.core.errors import EgressDenied, ProviderError
from shank_assistant.generation.llm_client import (
    GenerationRequest,
    GenerationResult,
    Role,
    Usage,
)
from shank_assistant.guardrails.egress import (
    EXTENSION_KEY,
    EgressPolicy,
    EgressRequest,
    GuardedTransport,
)

RETRY_STATUS = frozenset({429, 500, 502, 503, 504})


class RateLimited(ProviderError):
    pass


class _Hosted:
    name = "hosted"
    host = ""
    base = ""

    def __init__(
        self,
        model: str,
        key: SecretStr,
        policy: EgressPolicy,
        allowlist: tuple[str, ...],
        timeout_s: float = 30.0,
        max_backoff_s: float = 5.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if model not in allowlist:
            raise ProviderError(f"model not in allowlist: {model}", provider=self.name)
        self.model, self._key, self._policy = model, key, policy
        self._timeout, self._backoff = timeout_s, max_backoff_s
        self._client = httpx.Client(
            transport=GuardedTransport(policy, transport), timeout=timeout_s
        )
        self.last_stats: dict[str, Any] = {}
        self.attempts = 0

    # -- provider specifics -----------------------------------------------------------------------
    def _headers(self) -> dict[str, str]:
        raise NotImplementedError

    def _payload(self, request: GenerationRequest) -> tuple[str, dict[str, Any]]:
        raise NotImplementedError

    def _parse(self, data: dict[str, Any]) -> tuple[str, Usage, str | None]:
        raise NotImplementedError

    # -- shared -----------------------------------------------------------------------------------
    def ticket(self, request: GenerationRequest) -> EgressRequest:
        return EgressRequest(
            provider=self.name,
            purpose=request.purpose,
            classifications=tuple(m.classification for m in request.messages),
            internal_egress_approved=request.internal_egress_approved,
            payload_scan_passed=request.payload_scan_passed,
        )

    def send(
        self, method: str, path: str, ticket: EgressRequest, body: Any = None
    ) -> httpx.Response:
        req = self._client.build_request(
            method,
            self.base + path,
            headers=self._headers(),
            json=body,
            extensions={EXTENSION_KEY: ticket},
        )
        try:
            return self._client.send(req)
        except EgressDenied:
            raise
        except httpx.HTTPError as exc:  # message has no key: headers are not in str(exc)
            raise ProviderError(
                f"transport error: {type(exc).__name__}", provider=self.name
            ) from None

    def generate(
        self, request: GenerationRequest, *, cancel: threading.Event | None = None
    ) -> GenerationResult:
        path, body = self._payload(request)
        ticket = self.ticket(request)
        t0 = time.perf_counter()
        self.attempts = 0  # every request sent counts against the provider's quota
        for attempt in range(2):
            if cancel is not None and cancel.is_set():
                raise ProviderError("cancelled", provider=self.name)
            self.attempts += 1
            resp = self.send("POST", path, ticket, body)
            if resp.status_code in RETRY_STATUS and attempt == 0:
                wait = _retry_after(resp.headers.get("retry-after"), self._backoff)
                if wait is None:
                    break
                time.sleep(wait)
                continue
            break
        if resp.status_code == 429:
            raise RateLimited("rate limited (429)", provider=self.name)
        if resp.status_code >= 400:
            raise ProviderError(f"HTTP {resp.status_code}", provider=self.name)
        try:
            text, usage, finish = self._parse(resp.json())
        except (ValueError, KeyError, IndexError, TypeError):
            raise ProviderError("malformed provider response", provider=self.name) from None
        self.last_stats = {
            "provider": self.name,
            "model": self.model,
            "prompt_tokens": usage.prompt_tokens,
            "completion_tokens": usage.completion_tokens,
            # the provider's own limits for THIS account (authoritative quota evidence)
            "ratelimit": {k: v for k, v in resp.headers.items() if k.startswith("x-ratelimit")},
        }
        return GenerationResult(
            text=text,
            provider=self.name,
            model=self.model,
            usage=usage,
            latency_ms=(time.perf_counter() - t0) * 1000,
            finish_reason=finish,
        )

    def resident_gb(self) -> float:
        return 0.0

    def unload(self) -> None:
        return None


def _retry_after(value: str | None, cap: float) -> float | None:
    if value is None:
        return 1.0
    try:
        wait = float(value)
    except ValueError:
        return 1.0
    return wait if wait <= cap else None  # long waits: fail fast, fall back instead


class _OpenAICompatible(_Hosted):
    path = "/chat/completions"

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._key.get_secret_value()}"}

    def _payload(self, request: GenerationRequest) -> tuple[str, dict[str, Any]]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": m.role.value, "content": m.content} for m in request.messages],
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
        }
        if request.response_schema is not None:
            body["response_format"] = {"type": "json_object"}
        return self.path, body

    def _parse(self, data: dict[str, Any]) -> tuple[str, Usage, str | None]:
        choice = data["choices"][0]
        u = data.get("usage") or {}
        return (
            str(choice["message"].get("content") or ""),  # reasoning models may return null
            Usage(
                prompt_tokens=u.get("prompt_tokens"), completion_tokens=u.get("completion_tokens")
            ),
            choice.get("finish_reason"),
        )


class GroqClient(_OpenAICompatible):
    name = "groq"
    host = "api.groq.com"
    base = "https://api.groq.com/openai/v1"


class OpenRouterClient(_OpenAICompatible):
    name = "openrouter"
    host = "openrouter.ai"
    base = "https://openrouter.ai/api/v1"

    def __init__(
        self,
        model: str,
        key: SecretStr,
        policy: EgressPolicy,
        allowlist: tuple[str, ...],
        **kw: Any,
    ) -> None:
        if not model.endswith(":free"):
            raise ProviderError(
                "OpenRouter: only ':free' model ids are permitted", provider="openrouter"
            )
        super().__init__(model, key, policy, allowlist, **kw)

    def _payload(self, request: GenerationRequest) -> tuple[str, dict[str, Any]]:
        path, body = super()._payload(request)
        # one model, no alternates: OpenRouter can never route to a different (paid) model
        body["provider"] = {"allow_fallbacks": False}
        return path, body


class GeminiClient(_Hosted):
    name = "gemini"
    host = "generativelanguage.googleapis.com"
    base = "https://generativelanguage.googleapis.com/v1beta"

    def _headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self._key.get_secret_value()}

    def _payload(self, request: GenerationRequest) -> tuple[str, dict[str, Any]]:
        system = "\n\n".join(m.content for m in request.messages if m.role == Role.SYSTEM)
        contents = [
            {
                "role": "model" if m.role == Role.ASSISTANT else "user",
                "parts": [{"text": m.content}],
            }
            for m in request.messages
            if m.role != Role.SYSTEM
        ]
        cfg: dict[str, Any] = {
            "temperature": request.temperature,
            "maxOutputTokens": request.max_tokens,
        }
        if request.response_schema is not None:
            cfg["responseMimeType"] = "application/json"
        body: dict[str, Any] = {"contents": contents, "generationConfig": cfg}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        return f"/models/{self.model}:generateContent", body

    def _parse(self, data: dict[str, Any]) -> tuple[str, Usage, str | None]:
        cand = data["candidates"][0]
        text = "".join(p.get("text", "") for p in cand["content"]["parts"])
        u = data.get("usageMetadata") or {}
        return (
            text,
            Usage(
                prompt_tokens=u.get("promptTokenCount"),
                completion_tokens=u.get("candidatesTokenCount"),
            ),
            cand.get("finishReason"),
        )


def parse_json_or_none(text: str) -> dict[str, Any] | None:
    try:
        out = json.loads(text)
    except ValueError:
        return None
    return out if isinstance(out, dict) else None
