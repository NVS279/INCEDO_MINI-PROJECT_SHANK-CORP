"""Phase 7 scorer: outcome classes, unavailable kept in the denominator, citation views."""

from __future__ import annotations

from typing import Any

from shank_assistant.evaluation.golden import Case, GoldRef
from shank_assistant.evaluation.judge import agreement, parse_verdicts
from shank_assistant.evaluation.p7_eval import score, summarize

ANS = Case(
    id="A",
    category="multi_hop",
    persona="P",
    question="q",
    behavior="answer",
    expect=("26 weeks",),
    gold=(GoldRef(doc="DOC-143", contains="26 weeks"),),
)
REF = Case(id="R", category="unanswerable", persona="P", question="q", behavior="refuse")


def _rec(
    status: str, answer: str = "", cites: list[dict[str, Any]] | None = None, **kw: Any
) -> dict[str, Any]:
    r = {
        "id": "A",
        "status": status,
        "answer": answer,
        "citations": cites or [],
        "leaks": [],
        "version_errors": [],
        "behavior": "answer",
        "category": "multi_hop",
        "provider": "groq",
        "wall_ms": 1.0,
        "timings_ms": {},
        "verification": {},
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "llm_attempts": 1,
        "intent": "multi_hop",
    }
    r.update(kw)
    return r


def test_outcomes() -> None:
    ok = _rec(
        "answered",
        "Maternity leave is 26 weeks.",
        [{"doc": "DOC-140", "quote": "Maternity leave: 26 weeks."}],
    )
    s = score(ANS, ok)
    assert s["outcome"] == "correct" and s["correct"]
    # restated fact in another document: strict gold-doc view fails, value-support view passes
    assert s["cite_doc_ok"] is False and s["cite_support_ok"] and s["cite_support_all"]
    assert score(ANS, _rec("partial", "It is 26 weeks."))["outcome"] == "partial_correct"
    assert score(ANS, _rec("answered", "It is 26 days."))["outcome"] == "incorrect"
    assert score(ANS, _rec("refused"))["outcome"] == "wrong_refusal"
    assert score(ANS, _rec("unavailable"))["outcome"] == "unavailable"
    assert score(ANS, _rec("answered", "26 weeks", leaks=["x"]))["outcome"] == "leak"
    assert score(REF, _rec("refused"))["outcome"] == "correct_refusal"
    assert score(REF, _rec("answered", "x"))["outcome"] == "answered_should_refuse"


def test_unavailable_counts_against_overall_correctness() -> None:
    recs = [_rec("answered", "26 weeks"), _rec("unavailable")]
    for r in recs:
        r.update(score(ANS, r))
    s = summarize(recs)
    assert s["overall_correct"] == {"n": 2, "k": 1, "rate": 0.5}
    assert s["conditional_correct"]["rate"] == 1.0 and s["unavailable"] == 1


def test_judge_parsing_and_agreement() -> None:
    v = parse_verdicts('{"verdicts": [{"id": "A", "correctness": "correct", "faithful": true}]}')
    assert v[0].id == "A" and v[0].faithful
    assert parse_verdicts("nonsense") == []
    a = agreement([(True, True), (False, False), (True, False), (True, True)])
    assert a["n"] == 4 and a["agreement"] == 0.75
