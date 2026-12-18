"""Routed generation (Phase 6): eligible free hosted providers first, local Ollama always last.

Per hosted candidate, in configured order, BEFORE any byte is sent:
  1. egress policy (classification, approvals, payload scan, provider eligibility, host);
  2. circuit breaker (recent failures => skip for a cooldown);
  3. free-tier quota (would this request exceed any configured limit?).
A hosted failure (timeout, 5xx, 429) falls back to the next candidate; nothing is ever retried on
a PAID endpoint because none is configured. If no hosted provider serves, the local model runs
inside the process-wide RAM admission lock (one heavy model at a time). Never falls back after
content was returned. Which provider served, and why others were skipped, is recorded.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from typing import Any

from shank_assistant.core.audit import AuditLog
from shank_assistant.core.errors import HostedQuotaExhausted, ProviderError, ResourceUnavailable
from shank_assistant.core.resources import HeavyModelLock, available_ram_gb
from shank_assistant.generation.hosted_clients import RateLimited, _Hosted
from shank_assistant.generation.llm_client import GenerationRequest, GenerationResult
from shank_assistant.generation.ollama_client import OllamaClient
from shank_assistant.generation.quota import CircuitBreaker, Limits, QuotaExceeded, QuotaTracker
from shank_assistant.guardrails.egress import EgressPolicy


class RoutedLLM:
    name = "routed"
    self_admits = True  # AnswerService must not wrap hosted calls in the local RAM lock

    def __init__(
        self,
        hosted: Sequence[tuple[_Hosted, Limits]],
        local: OllamaClient,
        policy: EgressPolicy,
        quota: QuotaTracker,
        lock: HeavyModelLock,
        est_ram_gb: float,
        min_free_ram_gb: float,
        breaker: CircuitBreaker | None = None,
        audit: AuditLog | None = None,
        local_fallback: bool = True,
    ) -> None:
        self.local_fallback = local_fallback
        self._hosted, self._local, self._policy = list(hosted), local, policy
        self._quota, self._lock, self._est, self._reserve = quota, lock, est_ram_gb, min_free_ram_gb
        self._breaker = breaker or CircuitBreaker()
        self._audit = audit
        self.last_stats: dict[str, Any] = {}
        self.release_heavy: Callable[[], bool] | None = None  # set by AnswerService wiring

    @property
    def host(self) -> str:
        return self._local.host

    def resident_gb(self) -> float:
        return self._local.resident_gb()

    def unload(self) -> None:
        self._local.unload()

    def eligible_hosted(self, request: GenerationRequest) -> list[str]:
        """Hosted providers the egress policy would allow for this payload (no quota check)."""
        return [
            c.name
            for c, _ in self._hosted
            if self._policy.decide(c.host, c.ticket(request)).allowed
        ]

    def generate(
        self, request: GenerationRequest, *, cancel: threading.Event | None = None
    ) -> GenerationResult:
        skipped: list[str] = []
        # conservative admission estimate: ~3 chars/token for the input + the full output allowance
        est_in = sum(len(m.content) for m in request.messages) // 3
        for client, limits in self._hosted:
            est = est_in + client.out_tokens(request)
            decision = self._policy.decide(client.host, client.ticket(request))
            if not decision.allowed:
                skipped.append(f"{client.name}:egress")
                continue
            if not self._breaker.allow(client.name):
                skipped.append(f"{client.name}:circuit_open")
                continue
            try:  # P9 closing pass: atomic reservation (call + one retry, estimated tokens)
                res = self._quota.reserve(client.name, limits, est)
            except QuotaExceeded:
                skipped.append(f"{client.name}:quota")
                continue
            try:
                out = client.generate(request, cancel=cancel)
            except RateLimited:  # rejected: requests count, tokens were not consumed
                self._quota.settle(res, getattr(client, "attempts", 1), 0, limits)
                self._breaker.failure(client.name, open_now=True)
                skipped.append(f"{client.name}:rate_limited")
                continue
            except ProviderError as exc:  # message carries status only, never a key
                # failed/cancelled: tokens may have been consumed -> keep the estimate
                self._quota.settle(res, getattr(client, "attempts", 1), None, limits)
                self._breaker.failure(client.name)
                skipped.append(f"{client.name}:error" + (f"({exc})"[:24] if str(exc) else ""))
                continue
            except BaseException:
                # unexpected failure: keep the whole reservation (conservative), then re-raise
                self._quota.settle(res, res.requests, None, limits)
                raise
            used = (out.usage.prompt_tokens or 0) + (out.usage.completion_tokens or 0)
            self._quota.settle(res, getattr(client, "attempts", 1), used or None, limits)
            self._breaker.success(client.name)
            self.last_stats = {**client.last_stats, "skipped": skipped}
            self._log(out.provider, request, skipped)
            return out.model_copy(update={"fallback_from": tuple(skipped)})
        if not self.local_fallback:
            # controlled comparison: never substitute the local model silently
            raise ProviderError("no hosted provider served: " + ",".join(skipped)[:120])

        # local (offline / sensitive / fallback path): admitted like any heavy model. Making
        # room (unloading the reranker) happens INSIDE the lock so it never races a rerank.
        def make_room() -> None:
            if available_ram_gb() < self._est + self._reserve and self.release_heavy is not None:
                self.release_heavy()

        try:
            with self._lock.admit(
                self._local.model, self._est, self._local.resident_gb(), make_room=make_room
            ):
                out = self._local.generate(request, cancel=cancel)
        except (ProviderError, ResourceUnavailable) as exc:
            if (
                skipped
                and all(s.endswith(":quota") for s in skipped if ":egress" not in s)
                and any(s.endswith(":quota") for s in skipped)
            ):
                raise HostedQuotaExhausted(f"local unavailable ({exc.code})") from exc
            raise
        self.last_stats = {**self._local.last_stats, "skipped": skipped}
        self._log("ollama", request, skipped)
        return out.model_copy(update={"fallback_from": tuple(skipped)})

    def status(self) -> list[dict[str, Any]]:
        """Per hosted provider: breaker state and today's quota use vs limits (no secrets)."""
        out = []
        for client, limits in self._hosted:
            u = self._quota.usage(client.name)
            out.append({"provider": client.name, "model": getattr(client, "model", ""),
                        **self._breaker.state(client.name), "usage": u,
                        "limits": {"rpm": limits.rpm, "rpd": limits.rpd, "tpm": limits.tpm,
                                   "tpd": limits.tpd}})  # fmt: skip
        return out

    def _log(self, provider: str, request: GenerationRequest, skipped: list[str]) -> None:
        if self._audit is not None:  # provider + classification only; never content
            self._audit.record(
                "system",
                "llm_route",
                provider,
                request.purpose,
                {"classification": request.classification.name, "skipped": skipped},
            )
