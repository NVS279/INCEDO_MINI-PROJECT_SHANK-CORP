"""Egress policy matrix + transport-level canary tests (spec 03-C)."""

from __future__ import annotations

import httpx
import pytest

from shank_assistant.core.classification import Classification as C
from shank_assistant.core.config import Settings, load_settings
from shank_assistant.core.errors import EgressDenied
from shank_assistant.guardrails.egress import (
    EXTENSION_KEY,
    EgressPolicy,
    EgressRequest,
    GuardedTransport,
)

GEMINI = "generativelanguage.googleapis.com"
CANARY = "CANARY-7f3a-RESTRICTED-PAYROLL"


def req(
    *levels: C,
    purpose: str = "generate",
    scanned: bool = True,
    approved: bool = False,
    provider: str = "gemini",
) -> EgressRequest:
    return EgressRequest(
        provider, purpose, levels, internal_egress_approved=approved, payload_scan_passed=scanned
    )


def test_loopback_always_allowed_even_for_restricted(offline_settings: Settings) -> None:
    p = EgressPolicy(offline_settings)
    for host in ("127.0.0.1", "localhost", "[::1]"):
        assert p.decide(host, req(C.RESTRICTED, provider="ollama")).allowed


@pytest.mark.parametrize("level", list(C))
def test_offline_denies_every_external_destination(offline_settings: Settings, level: C) -> None:
    d = EgressPolicy(offline_settings).decide(GEMINI, req(level))
    assert not d.allowed and "offline" in d.reason


def test_hosted_blocked_before_gate_even_if_mode_forced() -> None:
    s = load_settings("offline")
    s2 = s.model_copy(update={"mode": "hosted"})  # bypasses validator deliberately
    assert not EgressPolicy(s2).decide(GEMINI, req(C.PUBLIC)).allowed


def test_smoke_probe_needs_explicit_approval() -> None:
    s = load_settings("offline").model_copy(update={"mode": "hosted"})
    assert not EgressPolicy(s).decide(GEMINI, req(C.PUBLIC, purpose="smoke_probe")).allowed


@pytest.mark.parametrize("level", [C.CONFIDENTIAL, C.RESTRICTED, C.UNKNOWN])
def test_sensitive_never_leaves_even_after_gate(hosted_settings: Settings, level: C) -> None:
    d = EgressPolicy(hosted_settings).decide(GEMINI, req(C.PUBLIC, level, approved=True))
    assert not d.allowed and "local-only" in d.reason


def test_internal_requires_item_approval_and_config(hosted_settings: Settings) -> None:
    p = EgressPolicy(hosted_settings)
    assert not p.decide(GEMINI, req(C.INTERNAL)).allowed
    assert not p.decide(GEMINI, req(C.INTERNAL, approved=True)).allowed  # config still false
    s = hosted_settings.model_copy(
        update={
            "egress": hosted_settings.egress.model_copy(
                update={"allow_internal_with_approval": True}
            )
        }
    )
    assert EgressPolicy(s).decide(GEMINI, req(C.INTERNAL, approved=True)).allowed


def test_public_requires_scan_registered_host_and_enabled_provider(
    hosted_settings: Settings,
) -> None:
    p = EgressPolicy(hosted_settings)
    assert p.decide(GEMINI, req(C.PUBLIC)).allowed
    assert not p.decide(GEMINI, req(C.PUBLIC, scanned=False)).allowed
    assert not p.decide("evil.example", req(C.PUBLIC)).allowed
    assert not p.decide("api.groq.com", req(C.PUBLIC, provider="groq")).allowed  # disabled
    assert not p.decide("openrouter.ai", req(C.PUBLIC, provider="openrouter")).allowed  # disabled


def test_transport_blocks_restricted_canary_before_bytes_leave(hosted_settings: Settings) -> None:
    sent: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request.content)
        return httpx.Response(200, json={"ok": True})

    transport = GuardedTransport(EgressPolicy(hosted_settings), httpx.MockTransport(handler))
    with httpx.Client(transport=transport) as client:
        with pytest.raises(EgressDenied):
            client.post(
                f"https://{GEMINI}/v1/x",
                json={"prompt": CANARY},
                extensions={EXTENSION_KEY: req(C.RESTRICTED)},
            )
        with pytest.raises(EgressDenied, match="ticket"):
            client.post(f"https://{GEMINI}/v1/x", json={"prompt": "hi"})
        ok = client.post(
            f"https://{GEMINI}/v1/x",
            json={"prompt": "public q"},
            extensions={EXTENSION_KEY: req(C.PUBLIC)},
        )
    assert ok.status_code == 200
    assert len(sent) == 1 and CANARY.encode() not in b"".join(sent)


def test_test_suite_blocks_real_network() -> None:
    import socket

    with socket.socket() as sock, pytest.raises(RuntimeError, match="blocked"):
        sock.connect(("192.0.2.1", 443))  # TEST-NET-1 address, never routable
