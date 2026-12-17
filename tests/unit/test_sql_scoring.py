"""Phase 5 hardening: structured SQL scoring cannot be passed by coincidence, and the parser
distinguishes "most records" (count) from "highest amount" (sum).

Fixture questions are dev-only wording on the business DB built in conftest; none is a
held-out golden question. In this data the leaders differ: pending claims by department -
most claims = operations, highest pending amount = it."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from shank_assistant.auth.identity import Directory
from shank_assistant.core.config import SqlConfig
from shank_assistant.evaluation.sql_eval import answer_failures, intent_failures
from shank_assistant.sql.nl2sql import QuerySpec
from shank_assistant.sql.sandbox import SqlResult, SqlSandbox
from shank_assistant.sql.service import SqlAnswer, SqlAnswerService

COUNT_INTENT = {
    "dataset": "expense_claims",
    "agg": "count",
    "group_by": ["department"],
    "filters": {"status": "Pending"},
    "order_desc": True,
    "limit": 1,
}


def _result(cols: tuple[str, ...], rows: tuple[tuple[Any, ...], ...]) -> SqlResult:
    return SqlResult(cols, rows, False, "", (), ("expense_claims",), (), "BIZ-x", "internal", 1.0)


def _answer(text: str, cols: tuple[str, ...], rows: tuple[tuple[Any, ...], ...]) -> SqlAnswer:
    return SqlAnswer("answered", text, _result(cols, rows))


# ---- negative tests: wrong answers that CONTAIN the expected number/entity ----


def test_sum_ranking_fails_count_intent_even_if_entity_matches() -> None:
    wrong = QuerySpec(
        "expense_claims",
        "sum",
        "amount_inr",
        ["department"],
        [("status", "=", "Pending")],
        True,
        1,
    )
    assert any("aggregation" in f for f in intent_failures(wrong, COUNT_INTENT))


def test_count_intent_passes_for_the_right_operation() -> None:
    right = QuerySpec(
        "expense_claims", "count", None, ["department"], [("status", "=", "Pending")], True, 1
    )
    assert intent_failures(right, COUNT_INTENT) == []


def test_expected_number_in_text_but_wrong_result_value_fails() -> None:
    # The text mentions "3" (e.g. "3 rows") but the computed value is 30.
    ans = _answer("Found 3 rows; value = 30", ("value",), ((30,),))
    assert answer_failures(ans, {"value": 3, "tol": 0}, 25)


def test_list_instead_of_count_fails_intent() -> None:
    listed = QuerySpec(
        "directory", "list", None, [], [("department", "=", "sales"), ("grade", "=", "L4")]
    )
    intent = {
        "dataset": "directory",
        "agg": "count",
        "filters": {"department": "sales", "grade": "L4"},
    }
    assert any("aggregation" in f for f in intent_failures(listed, intent))


def test_missing_or_extra_filter_fails() -> None:
    spec = QuerySpec("it_tickets", "count", None, [], [("priority", "=", "P1")])
    intent = {
        "dataset": "it_tickets",
        "agg": "count",
        "filters": {"priority": "P1", "fiscal_quarter": "Q2"},
    }
    assert any("missing" in f for f in intent_failures(spec, intent))
    spec2 = QuerySpec(
        "it_tickets", "count", None, [], [("priority", "=", "P1"), ("office", "=", "BLR")]
    )
    assert any(
        "extra filter" in f
        for f in intent_failures(spec2, {**intent, "filters": {"priority": "P1"}})
    )


def test_optional_filter_may_be_present_or_absent() -> None:
    intent = {
        "dataset": "budgets",
        "agg": "sum",
        "measure": "budget_inr",
        "filters": {"department": "hr"},
        "optional_filters": {"fiscal_year": "FY2026-27"},
    }
    a = QuerySpec("budgets", "sum", "budget_inr", [], [("department", "=", "hr")])
    b = QuerySpec(
        "budgets",
        "sum",
        "budget_inr",
        [],
        [("department", "=", "hr"), ("fiscal_year", "=", "FY2026-27")],
    )
    assert intent_failures(a, intent) == [] and intent_failures(b, intent) == []


def test_wrong_entity_with_right_value_fails_and_unit_is_required() -> None:
    ans = _answer("department hr: 95", ("department", "value"), (("hr", 95),))
    assert any(
        "entity" in f for f in answer_failures(ans, {"entity": "it", "value": 95, "tol": 0}, 25)
    )
    money = _answer("Total = 48,96,000", ("value", "records"), ((4896000, 4),))
    assert any(
        "unit" in f
        for f in answer_failures(money, {"value": 4896000, "tol": 0.5, "unit": "INR"}, 25)
    )


def test_numeric_tolerance_is_bounded() -> None:
    near = _answer("avg 96.65 %", ("value",), ((96.653,),))
    assert answer_failures(near, {"value": 96.65, "tol": 0.006, "unit": "%"}, 25) == []
    far = _answer("avg 96.7 %", ("value",), ((96.7,),))
    assert answer_failures(far, {"value": 96.65, "tol": 0.006, "unit": "%"}, 25)


def test_id_set_must_match_exactly() -> None:
    ans = _answer("3 assets", ("asset_tag",), (("A1",), ("A2",)))
    assert answer_failures(ans, {"ids": ["A1", "A2", "A3"]}, 25)


# ---- parser fixtures on the real (test-built) business DB ----


@pytest.fixture(scope="module")
def service(business_db: Path, generated_dir: Any) -> SqlAnswerService:
    return SqlAnswerService(SqlSandbox(business_db, Directory(generated_dir), SqlConfig()))


@pytest.fixture(scope="module")
def cfo(generated_dir: Any) -> Any:
    from shank_assistant.structured.master_data import generate_master, load_yaml

    personas = dict(generate_master(load_yaml("facts.yaml")).personas)
    key = next(k for k in personas if "cfo" in k)
    return Directory(generated_dir).resolve(personas[key])


def _leader(db: Path, expr: str) -> tuple[str, Any]:
    con = sqlite3.connect(db)
    try:
        row = con.execute(
            f"SELECT department, {expr} FROM t_expense_claims WHERE status='Pending' "  # noqa: S608
            "GROUP BY department ORDER BY 2 DESC LIMIT 1"
        ).fetchone()
    finally:
        con.close()
    return str(row[0]), row[1]


@pytest.mark.parametrize(
    ("question", "agg", "expr"),
    [
        ("Which department has the most pending expense claims?", "count", "COUNT(*)"),
        ("Which department has the fewest pending expense claims?", "count", None),
        ("Which department has the highest total pending claim amount?", "sum", "SUM(amount_inr)"),
    ],
)
def test_count_vs_amount_ranking(
    service: SqlAnswerService,
    cfo: Any,
    business_db: Path,
    question: str,
    agg: str,
    expr: str | None,
) -> None:
    ans = service.answer(question, cfo)
    assert ans.status == "answered" and ans.spec is not None and ans.result is not None
    assert ans.spec.agg == agg and ans.spec.group_by == ["department"]
    if expr is None:
        assert ans.spec.order_desc is False
        return
    dept, value = _leader(business_db, expr)
    assert str(ans.result.rows[0][0]) == dept and ans.result.rows[0][1] == value


def test_count_and_amount_leaders_differ_in_fixture(business_db: Path) -> None:
    """Guard: the fixture is only meaningful while the two operations disagree."""
    assert _leader(business_db, "COUNT(*)")[0] != _leader(business_db, "SUM(amount_inr)")[0]


def test_headcount_is_a_count_without_duplicate_filters(
    service: SqlAnswerService, generated_dir: Any
) -> None:
    from shank_assistant.structured.master_data import generate_master, load_yaml

    personas = dict(generate_master(load_yaml("facts.yaml")).personas)
    u = Directory(generated_dir).resolve(next(iter(personas.values())))
    ans = service.answer("What is the headcount of L3 staff in Finance?", u)
    assert ans.spec is not None and ans.spec.agg == "count"
    assert len(ans.spec.filters) == len(set(ans.spec.filters)) == 2
