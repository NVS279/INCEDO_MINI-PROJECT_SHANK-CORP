"""Phase 3 query understanding: router, follow-up rewrite, plan, glossary, fiscal dates.

All deterministic: no model, no index. Each test states the behaviour a reviewer can check."""

from __future__ import annotations

from datetime import date

import pytest

from shank_assistant.core.config import QueryConfig
from shank_assistant.query.glossary import expand
from shank_assistant.query.plan import decompose, understand
from shank_assistant.query.rewrite import rewrite_followup
from shank_assistant.query.router import INTENTS, RETRIEVAL_INTENTS, route
from shank_assistant.retrieval.as_of import parse_temporal

TODAY = date(2026, 12, 1)


@pytest.mark.parametrize(
    ("question", "intent"),
    [
        ("Hi there!", "chit_chat"),
        ("thanks", "chit_chat"),
        ("Summarise the attached file", "attachment"),
        ("Please raise a ticket for my broken laptop", "action_draft"),
        ("What is the weather in Hyderabad tomorrow?", "out_of_scope"),
        ("Write some python code to sort a list", "out_of_scope"),
        ("What is the salary of Priya Sharma?", "sensitive"),
        ("How does the Gold plan compare with the Silver plan?", "compare"),
        ("What is the Sev1 update interval, and who approves the RCA?", "multi_hop"),
        ("leave", "ambiguous"),
        ("How many employees are in each office by department?", "structured"),
        ("What is the per diem for an L3 employee in Pune?", "policy"),
    ],
)
def test_router_intents(question: str, intent: str) -> None:
    assert route(question).intent == intent


def test_router_follow_up_needs_history() -> None:
    assert route("What about L5?", ("What is the corporate card limit for L3?",)).intent == (
        "follow_up"
    )
    assert route("What about L5?").intent != "follow_up"


def test_router_intent_set_is_closed() -> None:
    assert len(INTENTS) == 11 and set(INTENTS) > RETRIEVAL_INTENTS
    # Enterprise words beat the out-of-scope lexicon: a policy question is never refused.
    assert route("Is there a policy on watching cricket in the office?").intent != "out_of_scope"


def test_rewrite_slot_substitution_keeps_rest_of_question() -> None:
    rw = rewrite_followup("What about L5?", ("What is the corporate card limit for L3?",))
    assert rw.method == "slot:grade"
    assert rw.standalone == "What is the corporate card limit for L5?"


def test_rewrite_code_slot_only_replaces_same_prefix() -> None:
    rw = rewrite_followup("And PRJ-006?", ("What is the margin of PRJ-001?",))
    assert rw.standalone == "What is the margin of PRJ-006?"


def test_rewrite_pronoun_uses_previous_object() -> None:
    rw = rewrite_followup("Who approves it?", ("What is the bridge time for a Sev1 incident?",))
    assert rw.method == "pronoun" and "Sev1 incident" in rw.standalone


def test_rewrite_never_drops_identifier_typed_by_user() -> None:
    rw = rewrite_followup("Does DOC-067 apply?", ("What is the Sev1 bridge time?",))
    assert "DOC-067" in rw.standalone


def test_rewrite_without_history_is_identity() -> None:
    assert rewrite_followup("What about L5?", ()).standalone == "What about L5?"


def test_plan_never_carries_identity_and_current_date_wins() -> None:
    hist = ("What was the travel per diem on 1 May 2025?",)
    plan = understand("And for L5 as of 1 January 2026?", hist, TODAY, QueryConfig())
    assert plan.scope.as_of == date(2026, 1, 1) and plan.scope.explicit
    trace = plan.trace()
    assert "employee" not in str(trace).lower() and "principal" not in str(trace).lower()


def test_plan_history_is_bounded() -> None:
    hist = tuple(f"question {i} about L{i % 5 + 1}" for i in range(10))
    plan = understand("What about L2?", hist, TODAY, QueryConfig(max_history_turns=1))
    assert plan.standalone == "question 9 about L2"  # only the latest turn was used


def test_decompose_compare_and_multi_hop_are_bounded() -> None:
    subs = decompose("How does the Gold plan compare with the Silver plan?", "compare", 3)
    assert len(subs) == 2 and any("Silver" in s for s in subs)
    q = "What is A policy? What is B rule? What is C rule? What is D rule?"
    multi = decompose(q, "multi_hop", 3)
    assert len(multi) <= 3


def test_glossary_expansion_finds_acronyms() -> None:
    terms = {e.term for e in expand("What does MFA protect and what is the Sev1 MTTR?")}
    assert {"MFA", "MTTR"} <= terms


@pytest.mark.parametrize(
    ("question", "start", "end"),
    [
        ("What applied in Q1 FY2026-27?", date(2026, 4, 1), date(2026, 6, 30)),
        ("What applied in Q4 FY2025-26?", date(2026, 1, 1), date(2026, 3, 31)),
        ("What was the budget last fiscal year?", date(2025, 4, 1), date(2026, 3, 31)),
    ],
)
def test_fiscal_quarters_and_relative_years(question: str, start: date, end: date) -> None:
    sc = parse_temporal(question, TODAY)
    assert (sc.range_start, sc.as_of) == (start, end)
