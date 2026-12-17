"""P5 corrective pass: document / SQL / mixed routing through the REAL answer path.

Every test goes through `AnswerService.ask` (what the API calls) or the API itself, over the
ingested fixture corpus and the fixture business DB. The fake LLM only quotes evidence, so these
tests check routing, orchestration, authorization and citations, not answer wording.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import yaml
from tests.api_helpers import WEB, client_for, make_services, new_conversation, parse_sse

from shank_assistant.generation.answer_service import MISSING_DATA
from shank_assistant.sql.routing import route_question

EMP, CFO, CHRO = "SCE-0057", "SCE-0271", "SCE-0411"
TODAY = date(2026, 12, 17)
VARIATIONS = Path(__file__).parents[2] / "data" / "eval" / "routing_variations_p5.yaml"


@pytest.fixture(scope="module")
def svc(ingested: Any, corpus_root: Any, business_db: Any) -> Any:
    return make_services(ingested, corpus_root, sql_db=business_db)


def ask(svc: Any, q: str, who: str = EMP) -> Any:
    return svc.answers.ask(q, who, today=TODAY)


# -- classifier: the frozen variations (dev + independent) ------------------------------------
_CASES = yaml.safe_load(VARIATIONS.read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", _CASES, ids=[c["id"] for c in _CASES])
def test_frozen_routing_variations(case: dict[str, Any]) -> None:
    assert route_question(case["question"]).route == case["route"]


# -- the three live defects and independent variations ----------------------------------------
# The fixture corpus (20 documents) holds the travel policy but no leave policy, so the document
# part of these questions is the domestic per diem; the fake LLM quotes real evidence.
@pytest.mark.parametrize(
    ("question", "carried"),
    [
        ("How many employees are in the London office, and what is the domestic per diem for "
         "an L3 employee?", "London"),
        ("How many employees work in the Pune office, and what domestic per diem do L3 staff "
         "there get?", "Pune"),  # no policy keyword; entity carried to the document part
        ("How many people work in the Hyderabad office, and what is the domestic per diem for "
         "an L3 employee?", "Hyderabad"),
    ],
)  # fmt: skip
def test_mixed_question_answers_both_components(svc: Any, question: str, carried: str) -> None:
    res = ask(svc, question)
    assert res.route["data_route"]["route"] == "mixed"
    assert res.route["components"] == {"data": "answered", "document": "answered"}, res.answer
    assert res.sql_citations and res.citations and "[D1]" in res.answer
    doc_q = res.route["document_query"].lower()
    assert "how many" not in doc_q and carried.lower() in doc_q


def test_mixed_question_names_a_missing_document_part(svc: Any) -> None:
    # The live defect: the leave half was silently dropped. No leave policy in this corpus, so
    # the answer must keep the data part AND say which part is not answered.
    res = ask(
        svc,
        "How many employees are in the London office, and how many annual leave days do London "
        "staff get?",
    )
    assert res.route["components"]["data"] == "answered" and res.sql_citations
    assert res.status == "partial"
    assert 'Not answered: no verified document evidence was found for "how many annual leave' in (
        res.answer
    )


@pytest.mark.parametrize(
    "question",
    [
        "What is the per-kilometre reimbursement rate for using my own car on business?",
        "What is the reimbursement rate for using a personal car per kilometre?",
        "Which expense claims are reimbursable without a receipt?",
        "Who is eligible to claim reimbursement for home internet?",
        "How many days did employees have to submit expense claims in FY2025-26?",
    ],
)
def test_policy_questions_with_table_words_never_touch_sql(svc: Any, question: str) -> None:
    res = ask(svc, question)
    assert res.route["data_route"]["route"] == "document"
    assert "sql" not in res.route and not res.sql_citations
    assert "expense claims (own records)" not in res.answer


@pytest.mark.parametrize(
    ("question", "who", "dataset"),
    [
        ("What is the headcount of L4 staff in Sales?", EMP, "directory"),
        ("How many staff are in the Finance department?", EMP, "directory"),
        ("What is the total headcount in the London office?", EMP, "directory"),
        ("Which office has the most employees?", EMP, "directory"),
        ("What is the total amount of overdue invoices?", CFO, "invoices"),
        ("What is the average amount of my expense claims?", EMP, "expense_claims"),
    ],
)
def test_aggregations_execute_sql(svc: Any, question: str, who: str, dataset: str) -> None:
    res = ask(svc, question, who)
    assert res.route["data_route"]["route"] == "sql"
    assert res.route["sql"]["status"] == "answered", res.route["sql"]
    assert res.route["sql"]["dataset"] == dataset
    assert res.sql_citations and "[D1]" in res.answer and not res.citations


def test_headcount_is_a_count_not_a_row_listing(svc: Any) -> None:
    res = ask(svc, "What is the headcount of L4 staff in Sales?")
    assert re.search(r"\bthere (?:is|are) \d+ employees?\b", res.answer, re.I), res.answer


@pytest.mark.parametrize(
    "question",
    [
        "How many earned leave days did Om Bose take in H1 FY2026-27?",  # person not filterable
        "How many laptops are due for refresh in the Dubai office?",  # no such office
    ],
)
def test_unapplied_named_constraint_is_not_answered_from_sql(svc: Any, question: str) -> None:
    res = ask(svc, question, CHRO)
    assert res.route["sql"]["status"] == "unsupported"
    assert res.route["sql"]["reason"] == "unconsumed_entity"
    assert not res.sql_citations  # documents (own ACL) answer or abstain instead


# -- authorization: partial answers, no cross-path recovery -----------------------------------
def test_denied_sql_is_not_recovered_from_documents(svc: Any) -> None:
    res = ask(svc, "What was the total gross payroll for the Sales department in November 2026?")
    assert res.route["sql"]["status"] == "denied"
    assert res.status == "refused" and not res.retrieved  # no document retrieval at all
    assert not res.citations and not res.sql_citations
    assert not re.search(r"\d{4,}", res.answer)  # no values or counts


def test_partially_answerable_mixed_names_the_missing_part_without_disclosure(svc: Any) -> None:
    res = ask(
        svc,
        "What was the total payroll for the IT department in November 2026, and on which day "
        "are salaries paid?",
    )
    assert res.route["data_route"]["route"] == "mixed"
    assert res.route["components"]["data"] == "denied"
    assert MISSING_DATA["denied"] in res.answer
    assert not res.sql_citations and res.status in ("partial", "refused")
    # The document part was asked WITHOUT the payroll clause: nothing to recover it from.
    assert "payroll" not in res.route["document_query"].lower()
    data_note = res.answer.split(MISSING_DATA["denied"])[0]
    assert not re.search(r"\d{5,}", data_note)


def test_restricted_document_question_is_not_routed_to_sql(svc: Any) -> None:
    res = ask(svc, "What is the code name of the FY2026-27 transformation programme?")
    assert res.route["data_route"]["route"] == "document" and "sql" not in res.route


def test_unsupported_policy_question_retrieves_then_abstains_or_answers_from_documents(
    svc: Any,
) -> None:
    res = ask(svc, "What is the per-kilometre reimbursement rate for using my own car?")
    assert "sql" not in res.route  # never the expense table; retrieval decides sufficiency
    assert res.status in ("answered", "refused", "partial")


def test_version_questions_keep_temporal_routing(svc: Any) -> None:
    res = ask(svc, "What was the domestic per diem for an L3 employee on 1 June 2025?")
    assert res.route["data_route"]["route"] == "document"
    assert res.as_of.startswith("2025-06-01")


# -- citations through the API: metadata and authorization ------------------------------------
def test_mixed_citations_are_owner_scoped_and_version_metadata_is_never_invented(
    svc: Any, ingested: Any
) -> None:
    c = client_for(svc, EMP)
    cid = new_conversation(c)
    q = "How many employees are in the London office, and what is the domestic per diem for an L3?"
    r = c.post(f"/api/conversations/{cid}/ask", json={"question": q}, headers=WEB)
    msg = next(d for e, d in parse_sse(r.text) if e == "answer")["message"]
    assert msg["sql_citations"] and msg["citations"]
    for cit in msg["citations"]:
        doc = ingested.catalog.get_document(cit["doc_id"])
        assert (
            (cit["version"] == f"v{doc.policy_version}")
            if doc.policy_version
            else (cit["version"] == "")
        )
    mid = msg["message_id"]
    assert c.get(f"/api/messages/{mid}/citations/1").status_code == 200
    assert c.get(f"/api/messages/{mid}/sql-citations/1").status_code == 200
    other = client_for(svc, CFO)
    assert other.get(f"/api/messages/{mid}/citations/1").status_code == 404
    assert other.get(f"/api/messages/{mid}/sql-citations/1").status_code == 404


# -- SQL must not answer a broader or different question than asked ---------------------------
def test_currency_phrase_is_the_unit_not_a_filter(svc: Any) -> None:
    res = ask(svc, "What was the total November 2026 gross payroll in INR for the London office?",
              CFO)  # fmt: skip
    assert res.route["sql"]["status"] == "answered", res.route["sql"]
    assert "office = LON" in res.answer and "pay_currency" not in res.answer


@pytest.mark.parametrize(
    ("question", "reason"),
    [
        ("What was Gold attainment in April 2026?", "value_not_computable"),  # value, not rows
        (
            "How many employees were in the London office in H1?",
            "unconsumed_entity",
        ),  # no period col
    ],
)
def test_value_or_period_the_template_cannot_apply_falls_out_of_sql(
    svc: Any, question: str, reason: str
) -> None:
    res = ask(svc, question, CFO)
    assert res.route["sql"]["status"] == "unsupported" and res.route["sql"]["reason"] == reason
    assert not res.sql_citations


def test_mixed_outage_is_reported_as_unavailable_not_as_missing_evidence() -> None:
    from shank_assistant.generation.answer_service import AnswerResult, _merge_sql
    from shank_assistant.sql.service import SqlAnswer

    down = AnswerResult("r", "unavailable", "The assistant is temporarily unavailable.")
    part = SqlAnswer("answered", "There are 24 employees.", citation={"number": 1})
    res = _merge_sql(down, part, "how many leave days do London staff get?")
    assert res.status == "partial" and "There are 24 employees. [D1]" in res.answer
    assert "Not answered right now" in res.answer and "no verified document" not in res.answer
