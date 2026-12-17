"""P7 bounded quote repair through the REAL answer path (fixture corpus, fake model).

The fake model first copies the "..." placeholder (the measured local failure), then quotes the
evidence when asked once more. Repair is config-gated, happens at most once, and the repaired
draft is verified from scratch; a model that keeps failing is still refused.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from tests.api_helpers import QuoteFirstLineLLM, make_services

from shank_assistant.generation.answer_service import QUOTE_REPAIR
from shank_assistant.generation.llm_client import GenerationRequest, GenerationResult, Role

Q, EMP, TODAY = "What is the domestic per diem for an L3 employee?", "SCE-0057", date(2026, 12, 17)


class PlaceholderThenQuote(QuoteFirstLineLLM):
    def __init__(self, fix: bool = True) -> None:
        super().__init__()
        self.fix, self.saw_repair = fix, False

    def generate(self, request: GenerationRequest) -> GenerationResult:
        last = request.messages[-1]
        if last.role == Role.USER and last.content == QUOTE_REPAIR:
            self.saw_repair = True
            assert request.messages[-2].role == Role.ASSISTANT  # its own draft, same class
            assert request.messages[-2].classification == request.messages[1].classification
            if self.fix:
                return super().generate(request)
        self.calls += 1
        bad = {"answerable": True, "refusal_reason": "",
               "claims": [{"text": "The per diem is listed.",
                           "citations": [{"evidence_id": "E1", "quote": "..."}]}]}  # fmt: skip
        return GenerationResult(text=json.dumps(bad), provider="fake", model="fake", latency_ms=1)


def _svc(ingested: Any, corpus_root: Any, llm: Any, repair: bool) -> Any:
    svc = make_services(ingested, corpus_root, llm=llm)
    s = svc.answers.s
    svc.answers.s = s.model_copy(
        update={"generation": s.generation.model_copy(update={"quote_repair": repair})}
    )
    return svc


def test_placeholder_quote_is_repaired_once(ingested: Any, corpus_root: Any) -> None:
    llm = PlaceholderThenQuote()
    res = _svc(ingested, corpus_root, llm, True).answers.ask(Q, EMP, today=TODAY)
    assert llm.saw_repair and res.route["quote_repair"] == "succeeded"
    assert res.status in ("answered", "partial") and res.citations
    assert res.llm_stats["attempts"] == 2


def test_repair_off_or_failing_still_refuses(ingested: Any, corpus_root: Any) -> None:
    off = PlaceholderThenQuote()
    res = _svc(ingested, corpus_root, off, False).answers.ask(Q, EMP, today=TODAY)
    assert res.status == "refused" and not off.saw_repair and "quote_repair" not in res.route
    stuck = PlaceholderThenQuote(fix=False)
    res = _svc(ingested, corpus_root, stuck, True).answers.ask(Q, EMP, today=TODAY)
    assert res.status == "refused" and res.route["quote_repair"] == "attempted"
    assert res.reason == "no_verified_claims"
