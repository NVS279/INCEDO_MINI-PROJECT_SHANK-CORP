from __future__ import annotations

import threading

import pytest

from shank_assistant.core.classification import Classification as C
from shank_assistant.core.config import Settings
from shank_assistant.core.errors import EgressDenied, ProviderError
from shank_assistant.generation.llm_client import (
    ChatMessage,
    GenerationRequest,
    GenerationResult,
    LLMClient,
    ProviderGateway,
    Role,
)
from shank_assistant.guardrails.egress import EgressPolicy


class FakeClient:
    def __init__(self, name: str, host: str, fail: bool = False) -> None:
        self.name, self.host, self.fail, self.calls = name, host, fail, 0

    def generate(
        self, request: GenerationRequest, *, cancel: threading.Event | None = None
    ) -> GenerationResult:
        self.calls += 1
        if self.fail:
            raise ProviderError("boom", provider=self.name, retryable=True)
        return GenerationResult(text="ok", provider=self.name, model="m", latency_ms=1.0)


def make_req(level: C) -> GenerationRequest:
    return GenerationRequest(
        messages=(ChatMessage(role=Role.USER, content="q", classification=level),),
        payload_scan_passed=True,
    )


def test_fake_satisfies_protocol() -> None:
    assert isinstance(FakeClient("x", "h"), LLMClient)


def test_offline_skips_hosted_and_uses_local(offline_settings: Settings) -> None:
    hosted = FakeClient("gemini", "generativelanguage.googleapis.com")
    local = FakeClient("ollama", "127.0.0.1")
    res = ProviderGateway([hosted, local], EgressPolicy(offline_settings)).generate(
        make_req(C.PUBLIC)
    )
    assert res.provider == "ollama" and hosted.calls == 0 and res.fallback_from == ("gemini",)


def test_restricted_payload_never_reaches_hosted(hosted_settings: Settings) -> None:
    hosted = FakeClient("gemini", "generativelanguage.googleapis.com")
    gw = ProviderGateway([hosted], EgressPolicy(hosted_settings))
    with pytest.raises(EgressDenied):
        gw.generate(make_req(C.RESTRICTED))
    assert hosted.calls == 0


def test_provider_failure_falls_back(hosted_settings: Settings) -> None:
    hosted = FakeClient("gemini", "generativelanguage.googleapis.com", fail=True)
    local = FakeClient("ollama", "127.0.0.1")
    res = ProviderGateway([hosted, local], EgressPolicy(hosted_settings)).generate(
        make_req(C.PUBLIC)
    )
    assert res.provider == "ollama" and hosted.calls == 1


def test_all_failed_raises_provider_error(offline_settings: Settings) -> None:
    gw = ProviderGateway(
        [FakeClient("ollama", "127.0.0.1", fail=True)], EgressPolicy(offline_settings)
    )
    with pytest.raises(ProviderError):
        gw.generate(make_req(C.PUBLIC))


def test_cancel_stops_before_call(offline_settings: Settings) -> None:
    local = FakeClient("ollama", "127.0.0.1")
    ev = threading.Event()
    ev.set()
    with pytest.raises(ProviderError, match="cancelled"):
        ProviderGateway([local], EgressPolicy(offline_settings)).generate(
            make_req(C.PUBLIC), cancel=ev
        )
    assert local.calls == 0


def test_unlabelled_message_is_treated_as_unknown() -> None:
    assert ChatMessage(role=Role.USER, content="x").classification is C.UNKNOWN
