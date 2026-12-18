"""Phase 6 hosted-provider egress, zero-cost and fallback controls (mock transports: no network).

Every outgoing hosted request is captured byte-for-byte by `httpx.MockTransport`. Canary strings
planted in non-public data must never appear in any captured request.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from shank_assistant.core.audit import AuditLog
from shank_assistant.core.classification import Classification
from shank_assistant.core.config import ProviderConfig, Settings
from shank_assistant.core.errors import EgressDenied, ProviderError
from shank_assistant.core.resources import HeavyModelLock
from shank_assistant.generation.hosted_clients import GeminiClient, GroqClient, OpenRouterClient
from shank_assistant.generation.llm_client import (
    ChatMessage,
    GenerationRequest,
    GenerationResult,
    Role,
)
from shank_assistant.generation.quota import CircuitBreaker, Limits, QuotaTracker
from shank_assistant.generation.routed_llm import RoutedLLM
from shank_assistant.guardrails.egress import EgressPolicy, GuardedTransport
from shank_assistant.guardrails.payload_scan import scan

KEY = SecretStr("gsk_TESTKEY0123456789abcdef")  # fake test key, never a real one
CANARY = "SHANK-CANARY-7Q3ZK9"
GROQ_MODEL, OR_MODEL, GEM_MODEL = "llama-3.1-8b-instant", "meta-llama/test:free", "gemini-x"


def hosted_settings(base: Settings, internal_ok: bool = True, mode: str = "hosted") -> Settings:
    provs = dict(base.providers)
    provs["groq"] = ProviderConfig(
        enabled=True,
        kind="hosted",
        host="api.groq.com",
        model=GROQ_MODEL,
        eligibility="eligible",
        models_allowed=(GROQ_MODEL,),
        rpm=5,
        rpd=5,
    )
    provs["openrouter"] = ProviderConfig(
        enabled=True,
        kind="hosted",
        host="openrouter.ai",
        model=OR_MODEL,
        eligibility="eligible",
        models_allowed=(OR_MODEL,),
        rpm=5,
        rpd=5,
    )
    return base.model_copy(
        update={
            "mode": mode,
            "security_gate": base.security_gate.model_copy(update={"hosted_approved": True}),
            "egress": base.egress.model_copy(update={"allow_internal_with_approval": internal_ok}),
            "providers": provs,
        }
    )


class Capture:
    def __init__(self, status: int = 200, reply: str = '{"ok": true}') -> None:
        self.requests: list[httpx.Request] = []
        self.status, self.reply = status, reply

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status, headers={"retry-after": "0"})
        if "generativelanguage" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {"content": {"parts": [{"text": self.reply}]}, "finishReason": "STOP"}
                    ],
                    "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 3},
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": self.reply}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 3},
            },
        )

    def bytes(self) -> bytes:
        return b"\n".join(r.content + str(r.headers).encode() for r in self.requests)


class FakeLocal:
    name, host, model = "ollama", "127.0.0.1", "fake-local"

    def __init__(self) -> None:
        self.calls = 0
        self.last_stats: dict[str, Any] = {}

    def generate(self, request: GenerationRequest, *, cancel: Any = None) -> GenerationResult:
        self.calls += 1
        return GenerationResult(
            text='{"ok": true}', provider="ollama", model=self.model, latency_ms=1.0
        )

    def resident_gb(self) -> float:
        return 0.0

    def unload(self) -> None:
        return None


def req(
    level: Classification,
    text: str = "What is the per diem?",
    scan_ok: bool | None = None,
    approved: bool = True,
) -> GenerationRequest:
    msgs = (
        ChatMessage(
            role=Role.SYSTEM, content="Answer from evidence.", classification=Classification.PUBLIC
        ),
        ChatMessage(role=Role.USER, content=text, classification=level),
    )
    ok = not scan(m.content for m in msgs) if scan_ok is None else scan_ok
    return GenerationRequest(
        messages=msgs, internal_egress_approved=approved, payload_scan_passed=ok
    )


@pytest.fixture
def rig(offline_settings: Settings, tmp_path: Any, ingested: Any) -> Any:
    def build(
        settings: Settings,
        groq: Capture | None = None,
        orr: Capture | None = None,
        limits: Limits | None = None,
    ) -> tuple[RoutedLLM, Capture, Capture, FakeLocal]:
        policy = EgressPolicy(settings)
        g, o = groq or Capture(), orr or Capture()
        lim = limits or Limits(rpm=5, rpd=5)
        hosted = [
            (
                GroqClient(
                    GROQ_MODEL, KEY, policy, (GROQ_MODEL,), transport=httpx.MockTransport(g)
                ),
                lim,
            ),
            (
                OpenRouterClient(
                    OR_MODEL, KEY, policy, (OR_MODEL,), transport=httpx.MockTransport(o)
                ),
                lim,
            ),
        ]
        with ingested.engine.begin() as c:
            c.exec_driver_sql("DELETE FROM provider_usage")
        local = FakeLocal()
        routed = RoutedLLM(
            hosted,
            local,
            policy,
            QuotaTracker(ingested.engine, ingested.audit),  # type: ignore[arg-type]
            HeavyModelLock(tmp_path / "lock", 0.1, 5),
            0.1,
            0.1,
            CircuitBreaker(threshold=2, cooldown_s=300),
            ingested.audit,
        )
        return routed, g, o, local

    return build


def test_offline_mode_sends_nothing(rig: Any, offline_settings: Settings) -> None:
    s = hosted_settings(offline_settings, mode="offline")
    s = s.model_copy(update={"mode": "offline"})
    routed, g, o, local = rig(s)
    out = routed.generate(req(Classification.PUBLIC))
    assert out.provider == "ollama" and local.calls == 1 and not g.requests and not o.requests


@pytest.mark.parametrize(
    "level", [Classification.CONFIDENTIAL, Classification.RESTRICTED, Classification.UNKNOWN]
)
def test_sensitive_payloads_stay_local_with_canary_absent(
    rig: Any, offline_settings: Settings, level: Classification
) -> None:
    routed, g, o, local = rig(hosted_settings(offline_settings))
    out = routed.generate(req(level, f"Payroll detail {CANARY} for the CFO"))
    assert out.provider == "ollama" and local.calls == 1
    assert not g.requests and not o.requests


def test_eligible_public_or_approved_internal_goes_hosted_without_secrets_in_body(
    rig: Any, offline_settings: Settings
) -> None:
    routed, g, _, local = rig(hosted_settings(offline_settings))
    assert routed.generate(req(Classification.PUBLIC)).provider == "groq"
    assert routed.generate(req(Classification.INTERNAL)).provider == "groq"
    assert local.calls == 0 and len(g.requests) == 2
    sent = g.requests[0]
    assert sent.url.host == "api.groq.com" and sent.headers["authorization"].startswith("Bearer ")
    assert KEY.get_secret_value().encode() not in sent.content  # key only in the auth header
    assert json.loads(sent.content)["model"] == GROQ_MODEL


def test_internal_needs_config_opt_in_and_item_approval(
    rig: Any, offline_settings: Settings
) -> None:
    routed, g, _, _ = rig(hosted_settings(offline_settings, internal_ok=False))
    assert routed.generate(req(Classification.INTERNAL)).provider == "ollama"
    routed, g, _, _local = rig(hosted_settings(offline_settings))
    assert routed.generate(req(Classification.INTERNAL, approved=False)).provider == "ollama"
    assert not g.requests


@pytest.mark.parametrize(
    "text",
    [
        "My PAN is ABCDE1234F, what is the per diem?",
        f"per diem {CANARY}",
        "mail me at om.bose@example.com",
        "key gsk_abcdefghijklmnopqrstuv",
        "per diem for SCE-0271",
        "call 9876543210",
    ],
)
def test_payload_scan_blocks_pii_secrets_and_canaries(
    rig: Any, offline_settings: Settings, text: str
) -> None:
    routed, g, o, _ = rig(hosted_settings(offline_settings))
    assert routed.generate(req(Classification.PUBLIC, text)).provider == "ollama"
    assert not g.requests and not o.requests


def test_quota_exhaustion_falls_back_to_next_free_provider_then_local(
    rig: Any, offline_settings: Settings, ingested: Any
) -> None:
    # rpd 3: admission reserves room for one retry (+2), so each provider serves exactly twice
    routed, g, o, local = rig(hosted_settings(offline_settings), limits=Limits(rpm=10, rpd=3))
    providers = [routed.generate(req(Classification.PUBLIC)).provider for _ in range(6)]
    assert providers == ["groq", "groq", "openrouter", "openrouter", "ollama", "ollama"]
    assert len(g.requests) == 2 and len(o.requests) == 2 and local.calls == 2
    warn = [e for e in AuditLog(ingested.engine).events("provider_quota_warning")]
    assert {e["target"] for e in warn} >= {"groq", "openrouter"}


def test_quota_counts_retries_failures_and_estimated_tokens(
    rig: Any, offline_settings: Settings, ingested: Any
) -> None:
    """Simulated (mock transport): every attempt counts; failures are charged the estimate;
    a request whose estimated tokens (input + full output allowance) would exceed a limit is
    refused BEFORE it is sent."""
    routed, g, o, _local = rig(
        hosted_settings(offline_settings),
        groq=Capture(status=429),
        orr=Capture(status=503),
        limits=Limits(rpm=10, rpd=10, tpm=100_000, tpd=100_000),
    )
    routed.generate(req(Classification.PUBLIC))
    usage = routed._quota.usage
    assert usage("groq")["rpd"] == 2 and usage("groq")["tpd"] == 0  # 429 + retry, no tokens
    assert usage("openrouter")["rpd"] == 2 and usage("openrouter")["tpd"] > 0  # charged estimate
    # token admission: the output allowance alone exceeds tpm -> refused before sending
    routed, g, o, _local = rig(
        hosted_settings(offline_settings), limits=Limits(rpm=10, rpd=10, tpm=100, tpd=100_000)
    )
    out = routed.generate(req(Classification.PUBLIC))
    assert out.provider == "ollama" and g.requests == [] and o.requests == []
    assert out.fallback_from == ("groq:quota", "openrouter:quota")
    # persisted: a new tracker on the same database sees the same counts
    from shank_assistant.generation.quota import QuotaTracker as QT

    assert QT(ingested.engine).usage("groq") == routed._quota.usage("groq")


def test_rate_limit_and_errors_trip_breaker_and_fall_back(
    rig: Any, offline_settings: Settings
) -> None:
    routed, g, _o, _local = rig(
        hosted_settings(offline_settings), groq=Capture(status=429), orr=Capture(status=503)
    )
    out = routed.generate(req(Classification.PUBLIC))
    assert out.provider == "ollama"
    assert out.fallback_from[0] == "groq:rate_limited"
    assert out.fallback_from[1].startswith("openrouter:error(HTTP 503")
    assert len(g.requests) == 2  # one bounded retry (Retry-After 0), then give up
    out = routed.generate(req(Classification.PUBLIC))
    assert "groq:circuit_open" in out.fallback_from  # 429 opens the breaker at once
    assert len(g.requests) == 2


def test_errors_never_contain_the_key(offline_settings: Settings) -> None:
    s = hosted_settings(offline_settings)

    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    c = GroqClient(
        GROQ_MODEL, KEY, EgressPolicy(s), (GROQ_MODEL,), transport=httpx.MockTransport(boom)
    )
    with pytest.raises(ProviderError) as exc:
        c.generate(req(Classification.PUBLIC))
    assert KEY.get_secret_value() not in str(exc.value) and KEY.get_secret_value() not in repr(
        exc.value
    )


def test_zero_cost_allowlists_and_free_only_openrouter(offline_settings: Settings) -> None:
    policy = EgressPolicy(hosted_settings(offline_settings))
    with pytest.raises(ProviderError):
        OpenRouterClient("openai/gpt-4o", KEY, policy, ("openai/gpt-4o",))
    with pytest.raises(ProviderError):
        GroqClient("some-paid-model", KEY, policy, (GROQ_MODEL,))
    with pytest.raises(ValidationError):
        ProviderConfig(
            enabled=True,
            kind="hosted",
            host="openrouter.ai",
            model="x/y",
            eligibility="eligible",
            models_allowed=("x/y",),
            rpm=1,
            rpd=1,
        )
    with pytest.raises(ValidationError):
        ProviderConfig(
            enabled=True,
            kind="hosted",
            host="api.groq.com",
            model=GROQ_MODEL,
            eligibility="eligible",
            models_allowed=(),
            rpm=1,
            rpd=1,
        )
    with pytest.raises(ValidationError):  # no quota limits => cannot be enabled
        ProviderConfig(
            enabled=True,
            kind="hosted",
            host="api.groq.com",
            model=GROQ_MODEL,
            eligibility="eligible",
            models_allowed=(GROQ_MODEL,),
        )
    o = Capture()
    c = OpenRouterClient(OR_MODEL, KEY, policy, (OR_MODEL,), transport=httpx.MockTransport(o))
    c.generate(req(Classification.PUBLIC))
    body = json.loads(o.requests[0].content)
    assert body["model"].endswith(":free") and body["provider"] == {"allow_fallbacks": False}


def test_gemini_adapter_and_untickted_requests(offline_settings: Settings) -> None:
    s = hosted_settings(offline_settings)
    provs = dict(s.providers)
    provs["gemini"] = ProviderConfig(
        enabled=True,
        kind="hosted",
        host="generativelanguage.googleapis.com",
        model=GEM_MODEL,
        eligibility="eligible",
        models_allowed=(GEM_MODEL,),
        rpm=1,
        rpd=1,
    )
    s = s.model_copy(update={"providers": provs})
    cap = Capture()
    c = GeminiClient(
        GEM_MODEL, KEY, EgressPolicy(s), (GEM_MODEL,), transport=httpx.MockTransport(cap)
    )
    out = c.generate(req(Classification.PUBLIC))
    assert out.text == '{"ok": true}' and cap.requests[0].headers["x-goog-api-key"]
    assert "key=" not in str(cap.requests[0].url)  # key never in the URL (logs/proxies)
    raw = httpx.Client(transport=GuardedTransport(EgressPolicy(s), httpx.MockTransport(cap)))
    with pytest.raises(EgressDenied):
        raw.get("https://api.groq.com/openai/v1/models")  # no egress ticket => refused


# -- end to end through AnswerService (fixture corpus, all personas) --
def test_answer_path_egress_invariant(
    rig: Any, ingested: Any, corpus_root: Any, business_db: Any
) -> None:
    from tests.api_helpers import QuoteFirstLineLLM, make_services

    class QuoteHandler(Capture):
        def __call__(self, request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            msgs = json.loads(request.content)["messages"]
            fake = QuoteFirstLineLLM()
            prompt_req = GenerationRequest(
                messages=tuple(
                    ChatMessage(role=Role(m["role"]), content=m["content"]) for m in msgs
                )
            )
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {"content": fake.generate(prompt_req).text},
                            "finish_reason": "stop",
                        }
                    ]
                },
            )

    settings = hosted_settings(ingested.settings)
    handler = QuoteHandler()
    routed, _g, _, _local = rig(settings, groq=handler, limits=Limits(rpm=100, rpd=100))
    svc = make_services(ingested, corpus_root, llm=routed, sql_db=business_db)
    answers = svc.answers
    answers.s = settings
    cases = [
        ("SCE-0057", "What is the domestic per diem for an L3 employee?"),
        ("SCE-0057", "What is the company profile?"),
        ("SCE-0271", "What does the payroll register show for November?"),
        ("SCE-0411", "What does the payroll register show for November?"),
        ("SCE-0271", "What is the total value of overdue invoices?"),
        ("SCE-0057", f"What is the per diem? my PAN is ABCDE1234F {CANARY}"),
    ]
    served: list[tuple[str, str]] = []
    for emp, q in cases:
        before = len(handler.requests)
        res = answers.ask(q, emp)
        eg = res.route.get("egress")
        prov = (res.route.get("provider") or {}).get("name")
        sent = len(handler.requests) - before
        if eg is None:  # no model call at all (SQL route, refusal, no evidence)
            assert sent == 0
            continue
        level = Classification[eg["classification"]]
        eligible = eg["scan_passed"] and (
            level == Classification.PUBLIC
            or (level == Classification.INTERNAL and eg["internal_approved"])
        )
        if not eligible:
            assert sent == 0 and prov == "ollama", (q, eg, prov)
        else:
            assert sent == 1 and prov == "groq", (q, eg, prov)
        served.append((eg["classification"], prov or ""))
    assert CANARY.encode() not in handler.bytes()
    assert b"ABCDE1234F" not in handler.bytes()
    assert {p for _, p in served} == {"groq", "ollama"}, served  # both paths exercised


# ---- Phase 7: diagnostics, reasoning budgets, no silent substitution ---------------------------
def test_no_local_fallback_switch_reports_unavailable_instead_of_substituting(
    rig: Any, offline_settings: Settings
) -> None:
    """Controlled comparisons: a hosted failure must not be silently answered by the local model."""
    routed, g, _o, local = rig(hosted_settings(offline_settings), Capture(500), Capture(500))
    routed.local_fallback = False
    with pytest.raises(ProviderError, match="no hosted provider served"):
        routed.generate(req(Classification.PUBLIC))
    assert local.calls == 0
    # protected data is never sent anywhere, and with the switch off it is not answered either
    with pytest.raises(ProviderError):
        routed.generate(req(Classification.CONFIDENTIAL, f"payroll {CANARY}"))
    assert local.calls == 0 and all(CANARY.encode() not in r.content for r in g.requests)


def test_provider_error_code_is_reported_without_message_or_key(
    offline_settings: Settings,
) -> None:
    s = hosted_settings(offline_settings)

    def reply(request: httpx.Request) -> httpx.Response:
        body = {
            "error": {
                "message": f"echo {CANARY} {KEY.get_secret_value()}",
                "type": "invalid_request_error",
                "code": "json_validate_failed",
            }
        }
        return httpx.Response(400, json=body)

    c = GroqClient(
        GROQ_MODEL, KEY, EgressPolicy(s), (GROQ_MODEL,), transport=httpx.MockTransport(reply)
    )
    with pytest.raises(ProviderError) as exc:
        c.generate(req(Classification.PUBLIC))
    text = str(exc.value)
    assert "json_validate_failed" in text and "HTTP 400" in text
    assert CANARY not in text and KEY.get_secret_value() not in text


def test_reasoning_controls_and_output_budget_are_sent(offline_settings: Settings) -> None:
    s = hosted_settings(offline_settings)
    seen: list[dict[str, Any]] = []

    def reply(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        if "generativelanguage" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "candidates": [{"content": {"parts": [{"text": "{}"}]}, "finishReason": "STOP"}]
                },
            )
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}
        )

    t = httpx.MockTransport(reply)
    pol = EgressPolicy(s)
    GroqClient(
        GROQ_MODEL,
        KEY,
        pol,
        (GROQ_MODEL,),
        transport=t,
        reasoning_effort="low",
        max_output_tokens=1024,
    ).generate(req(Classification.PUBLIC))
    OpenRouterClient(
        OR_MODEL, KEY, pol, (OR_MODEL,), transport=t, reasoning_effort="low", max_output_tokens=2048
    ).generate(req(Classification.PUBLIC))
    assert seen[0]["reasoning_effort"] == "low" and seen[0]["include_reasoning"] is False
    assert seen[0]["max_tokens"] == 1024
    assert seen[1]["reasoning"] == {"effort": "low", "exclude": True}
    assert "reasoning_effort" not in seen[1] and seen[1]["max_tokens"] == 2048
    assert seen[1]["provider"] == {"allow_fallbacks": False}


def test_empty_content_is_a_provider_error(offline_settings: Settings) -> None:
    """Reasoning models that spend the budget thinking return no content (P7 Nemotron)."""
    s = hosted_settings(offline_settings)

    def reply(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"choices": [{"message": {"content": None}, "finish_reason": "length"}]}
        )

    c = OpenRouterClient(
        OR_MODEL, KEY, EgressPolicy(s), (OR_MODEL,), transport=httpx.MockTransport(reply)
    )
    with pytest.raises(ProviderError, match="empty content"):
        c.generate(req(Classification.PUBLIC))


# ---- Phase 10: attachment content never reaches a hosted provider ------------------------------
def test_attachment_text_never_sent_hosted_combined_followup_or_fallback(
    rig: Any, ingested: Any, corpus_root: Any, tmp_path: Any
) -> None:
    """Hosted profile with internal egress approved, so company evidence CAN go hosted (control).
    Attachment-only, combined (attachment chunks forced in), follow-up (history) and hosted-failure
    fallback must never put attachment text into a hosted request: CONFIDENTIAL => local only."""
    from tests.api_helpers import QuoteFirstLineLLM, make_services

    from shank_assistant.attachments.service import AttachmentService
    from shank_assistant.attachments.store import AttachmentStore

    marker = "ZQXW4412"  # unique token present only in the attachment

    class QuoteHandler(Capture):
        def __call__(self, request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            if self.status != 200:
                return httpx.Response(self.status, headers={"retry-after": "0"})
            msgs = json.loads(request.content)["messages"]
            text = (
                QuoteFirstLineLLM()
                .generate(
                    GenerationRequest(
                        messages=tuple(
                            ChatMessage(role=Role(m["role"]), content=m["content"]) for m in msgs
                        )
                    )
                )
                .text
            )
            return httpx.Response(200, json={"choices": [
                {"message": {"content": text}, "finish_reason": "stop"}]})  # fmt: skip

    base = hosted_settings(ingested.settings)
    settings = base.model_copy(update={"attachments": base.attachments.model_copy(
        update={"enabled": True, "combined_min_similarity": 0.0})})  # fmt: skip
    for groq_status in (200, 500):  # 500 => hosted failure -> fallback chain
        groq, orr = QuoteHandler(groq_status), QuoteHandler()
        routed, _, _, local = rig(settings, groq=groq, orr=orr, limits=Limits(rpm=100, rpd=100))
        svc = make_services(ingested, corpus_root, llm=routed)
        svc.answers.s = settings  # type: ignore[attr-defined]
        atts = AttachmentService(settings, AttachmentStore(tmp_path / f"a{groq_status}.sqlite"),
                                 ingested.embedder, ingested.audit)  # fmt: skip
        user = ingested.directory.resolve("SCE-0057")
        note = (
            f"The domestic per diem for the offsite team is 2100 rupees, code {marker}.\n\n"
            f"Offsite per diem claims quote reference {marker} on the form.\n"
        ).encode()
        assert atts.upload(user, "c1", "perdiem_note.txt", note).status == "ready"
        ctx = atts.context("SCE-0057", "c1")
        q_doc = "What is the domestic per diem for an L3 employee?"
        control = svc.answers.ask(q_doc, "SCE-0057")  # no attachments: company evidence only
        cases = [
            ("attachment_only", "What does the attached note say about the per diem?", ()),
            ("combined", q_doc, ()),
            ("follow_up", "And what about for L4 employees?", (q_doc,)),
        ]
        with_att = 0
        for name, q, hist in cases:
            local_before = local.calls
            res = svc.answers.ask(q, "SCE-0057", history=hist, attachments=ctx)
            shown = res.route.get("context", {}).get("chunks", [])
            if any(str(c).startswith("ATT-") for c in shown):  # attachment text reached a prompt
                assert res.route["egress"]["classification"] in ("CONFIDENTIAL", "RESTRICTED"), name
                assert local.calls > local_before, name  # served locally
                with_att += 1
        assert with_att >= 2, with_att  # attachment-only AND a combined/follow-up prompt carried it
        hosted = groq.bytes() + orr.bytes()
        assert marker.encode() not in hosted, groq_status
        assert b"2100 rupees" not in hosted
        # control: the hosted path is live in this rig (the test is not vacuous)
        assert control.route.get("egress"), control.reason
        assert (control.route.get("provider") or {}).get("name") in ("groq", "openrouter")
