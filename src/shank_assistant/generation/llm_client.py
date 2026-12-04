"""Provider-agnostic LLM gateway contract (Phase 0). Adapters arrive in Phase 1 (Ollama) and
Phase 6/7 (hosted, only after the security gate).

Every adapter implements `LLMClient.generate`. `ProviderGateway` tries providers in configured
order, runs the egress policy *before* each attempt (including fallbacks) and never falls back
after content has been returned. Structured output is validated locally by the caller.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Sequence
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from shank_assistant.core.classification import Classification, strongest
from shank_assistant.core.errors import EgressDenied, ProviderError
from shank_assistant.guardrails.egress import EgressPolicy, EgressRequest


class Role(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


class ChatMessage(BaseModel):
    model_config = ConfigDict(frozen=True)
    role: Role
    content: str
    classification: Classification = Classification.UNKNOWN  # fail closed if unlabelled


class GenerationRequest(BaseModel):
    model_config = ConfigDict(frozen=True)
    messages: tuple[ChatMessage, ...]
    purpose: str = "generate"
    response_schema: dict[str, Any] | None = None
    max_tokens: int = Field(default=512, gt=0, le=8192)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    deadline_s: float = Field(default=45.0, gt=0)
    internal_egress_approved: bool = False
    payload_scan_passed: bool = False

    @property
    def classification(self) -> Classification:
        return strongest(m.classification for m in self.messages)


class Usage(BaseModel):
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class GenerationResult(BaseModel):
    text: str
    provider: str
    model: str
    usage: Usage = Usage()
    latency_ms: float
    finish_reason: str | None = None
    fallback_from: tuple[str, ...] = ()


@runtime_checkable
class LLMClient(Protocol):
    name: str
    host: str

    def generate(
        self, request: GenerationRequest, *, cancel: threading.Event | None = None
    ) -> GenerationResult: ...


class ProviderGateway:
    """Ordered fallback across adapters with per-attempt egress enforcement."""

    def __init__(self, clients: Sequence[LLMClient], policy: EgressPolicy) -> None:
        self._clients = list(clients)
        self._policy = policy

    def generate(
        self, request: GenerationRequest, *, cancel: threading.Event | None = None
    ) -> GenerationResult:
        start = time.monotonic()
        denied: list[str] = []
        failed: list[str] = []
        for client in self._clients:
            if cancel is not None and cancel.is_set():
                raise ProviderError("cancelled", provider=client.name)
            if time.monotonic() - start > request.deadline_s:
                break
            ticket = EgressRequest(
                provider=client.name,
                purpose=request.purpose,
                classifications=tuple(m.classification for m in request.messages),
                internal_egress_approved=request.internal_egress_approved,
                payload_scan_passed=request.payload_scan_passed,
            )
            if not self._policy.decide(client.host, ticket).allowed:
                denied.append(client.name)  # egress-ineligible: never attempted
                continue
            try:
                result = client.generate(request, cancel=cancel)
            except ProviderError:
                # Bounded retries/backoff live inside adapters (Phase 6/9); here we fall back.
                failed.append(client.name)
                continue
            return result.model_copy(update={"fallback_from": tuple(denied + failed)})
        if denied and not failed:
            raise EgressDenied("no provider is permitted for this payload")
        raise ProviderError("no provider produced a result", provider=",".join(denied + failed))
