"""Central egress policy: the single deterministic gate before ANY outbound request.

Applies to generation, rewrite, judge, guard, telemetry, retries, fallbacks and probes alike.
Rules are evaluated in order; the first deny wins (deny by default):

1. Loopback destinations (local Ollama, local services) are allowed - data never leaves the host.
2. Offline mode: every non-loopback destination is denied.
3. Hosted routing needs the Phase 6 gate, except explicitly approved synthetic smoke probes.
4. The destination must be the registered host of an enabled, eligible hosted provider.
5. Payload classification (strongest of all parts) must be PUBLIC, or INTERNAL with explicit
   item-level approval AND config permission. CONFIDENTIAL/RESTRICTED/UNKNOWN never leave.
6. A PII/secret scan must have passed (scanning itself arrives in Phase 6/8).

`GuardedTransport` enforces this on the HTTP layer, so a code path that forgets to call the
policy still cannot send bytes: requests without an attached `EgressRequest` are refused.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import httpx

from shank_assistant.core.classification import Classification, strongest
from shank_assistant.core.config import Settings
from shank_assistant.core.errors import EgressDenied

EXTENSION_KEY = "shank_egress"


@dataclass(frozen=True)
class EgressRequest:
    provider: str
    purpose: str  # generate | rewrite | judge | guard | telemetry | smoke_probe ...
    classifications: tuple[Classification, ...]
    internal_egress_approved: bool = False
    payload_scan_passed: bool = False


@dataclass(frozen=True)
class EgressDecision:
    allowed: bool
    reason: str
    effective_classification: Classification = field(default=Classification.UNKNOWN)


class EgressPolicy:
    def __init__(self, settings: Settings) -> None:
        self._s = settings
        self._local = {h.lower() for h in settings.egress.local_hosts}

    def is_local(self, host: str) -> bool:
        return host.lower().strip("[]") in self._local

    def decide(self, host: str, req: EgressRequest) -> EgressDecision:
        level = strongest(req.classifications)
        if self.is_local(host):
            return EgressDecision(True, "loopback destination", level)
        if self._s.mode == "offline":
            return EgressDecision(False, "offline mode denies all external network", level)
        probe = req.purpose == "smoke_probe" and self._s.security_gate.smoke_probes_approved
        if not self._s.security_gate.hosted_approved and not probe:
            return EgressDecision(False, "hosted routing blocked before Phase 6 gate", level)
        prov = self._s.providers.get(req.provider)
        if prov is None or prov.kind != "hosted":
            return EgressDecision(False, "provider not enabled", level)
        # Approved synthetic smoke probes may reach a registered hosted provider that is not yet
        # enabled (that is how free models/terms are verified); every rule below still applies.
        if not probe and not prov.enabled:
            return EgressDecision(False, "provider not enabled", level)
        if not probe and prov.eligibility != "eligible":
            return EgressDecision(False, f"provider eligibility={prov.eligibility}", level)
        if host.lower() != prov.host.lower():
            return EgressDecision(False, "destination host not registered for provider", level)
        if level >= Classification.CONFIDENTIAL:
            return EgressDecision(False, f"{level.name} data is local-only", level)
        if level == Classification.INTERNAL and not (
            req.internal_egress_approved and self._s.egress.allow_internal_with_approval
        ):
            return EgressDecision(False, "INTERNAL data lacks explicit egress approval", level)
        if not req.payload_scan_passed:
            return EgressDecision(False, "payload PII/secret scan not passed", level)
        return EgressDecision(True, "eligible public/approved payload", level)

    def enforce(self, host: str, req: EgressRequest) -> EgressDecision:
        decision = self.decide(host, req)
        if not decision.allowed:
            raise EgressDenied(decision.reason)
        return decision


class GuardedTransport(httpx.BaseTransport):
    """httpx transport that applies `EgressPolicy` to every request before bytes are sent."""

    def __init__(self, policy: EgressPolicy, inner: httpx.BaseTransport | None = None) -> None:
        self._policy = policy
        self._inner = inner or httpx.HTTPTransport()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        ticket = request.extensions.get(EXTENSION_KEY)
        if not isinstance(ticket, EgressRequest):
            raise EgressDenied("outbound request has no egress ticket")
        self._policy.enforce(request.url.host, ticket)
        return self._inner.handle_request(request)

    def close(self) -> None:
        self._inner.close()
