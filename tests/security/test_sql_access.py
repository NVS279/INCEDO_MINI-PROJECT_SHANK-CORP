"""Structured-data authorization (spec 01-B / 02-D tests): own records, manager team, Finance
budget, HR fields, unrelated role denial, forged IDs, subquery/union bypass, aggregate inference,
injection, errors/timeouts and arithmetic ground truth — all against the real sandbox."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from shank_assistant.auth.data_access import MIN_GROUP, RowKind, resolve_scope
from shank_assistant.auth.identity import Directory, UserContext
from shank_assistant.core.config import SqlConfig
from shank_assistant.core.errors import AccessDenied
from shank_assistant.sql import sandbox as sandbox_mod
from shank_assistant.sql.sandbox import SqlSandbox, SqlTimeout
from shank_assistant.sql.service import SqlAnswerService
from shank_assistant.sql.validator import SqlRejected, ValidatedQuery


@pytest.fixture(scope="module")
def directory(generated_dir: Any) -> Directory:
    return Directory(generated_dir)


@pytest.fixture(scope="module")
def personas() -> dict[str, str]:
    from shank_assistant.structured.master_data import generate_master, load_yaml

    return dict(generate_master(load_yaml("facts.yaml")).personas)


@pytest.fixture(scope="module")
def sb(business_db: Path, directory: Directory) -> SqlSandbox:
    return SqlSandbox(business_db, directory, SqlConfig())


def user(directory: Directory, personas: dict[str, str], key: str) -> UserContext:
    return directory.resolve(personas[key])


def base_rows(db: Path, sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    """Trusted ground truth straight from the base tables (test only)."""
    con = sqlite3.connect(db)
    try:
        return con.execute(sql, params).fetchall()
    finally:
        con.close()


def test_employee_sees_only_own_claims_even_with_forged_id(
    sb: SqlSandbox, business_db: Path, directory: Directory, personas: dict[str, str]
) -> None:
    u = user(directory, personas, "employee_it_l1")
    own = base_rows(
        business_db, "SELECT COUNT(*) FROM t_expense_claims WHERE employee_id=?", (u.employee_id,)
    )
    assert sb.execute(u, "SELECT COUNT(*) FROM expense_claims").rows[0][0] == own[0][0]
    cfo = personas["head_finance_cfo"]
    forged = sb.execute(u, f"SELECT COUNT(*) FROM expense_claims WHERE employee_id = '{cfo}'")
    assert forged.rows[0][0] == 0  # rows outside scope were never materialized


def test_manager_sees_team_rows_only(
    sb: SqlSandbox, business_db: Path, directory: Directory, personas: dict[str, str]
) -> None:
    u = user(directory, personas, "manager_operations_l3")
    teams = {p.split(":", 1)[1] for p in u.principals if p.startswith("team_mgmt:")}
    people = set(directory.members_of_teams(teams)) | {u.employee_id}
    got = sb.execute(u, "SELECT DISTINCT employee_id FROM expense_claims")
    assert {r[0] for r in got.rows} <= people
    marks = ",".join("?" for _ in people)
    want = base_rows(
        business_db,
        f"SELECT SUM(amount_inr) FROM t_expense_claims WHERE employee_id IN ({marks})",
        tuple(people),
    )
    assert sb.execute(u, "SELECT SUM(amount_inr) FROM expense_claims").rows[0][0] == want[0][0]


def test_department_head_budget_is_department_scoped(
    sb: SqlSandbox, directory: Directory, personas: dict[str, str]
) -> None:
    ops = user(directory, personas, "head_operations_services")
    rows = sb.execute(ops, "SELECT DISTINCT department FROM budgets").rows
    assert rows == (("operations",),)
    assert resolve_scope(ops, "budgets", directory).kind is RowKind.DEPARTMENTS
    cfo = user(directory, personas, "head_finance_cfo")
    assert len(sb.execute(cfo, "SELECT DISTINCT department FROM budgets").rows) == 8


def test_payroll_is_own_row_unless_named_grant(
    sb: SqlSandbox, business_db: Path, directory: Directory, personas: dict[str, str]
) -> None:
    emp = user(directory, personas, "employee_it_l1")
    total = sb.execute(emp, "SELECT SUM(gross_inr), COUNT(DISTINCT employee_id) FROM payroll")
    assert total.rows[0][1] == 1  # an aggregate cannot widen the scope
    head = user(directory, personas, "head_operations_services")
    assert sb.execute(head, "SELECT COUNT(DISTINCT employee_id) FROM payroll").rows[0][0] == 1
    chro = user(directory, personas, "head_hr_chro")
    assert sb.execute(chro, "SELECT COUNT(DISTINCT employee_id) FROM payroll").rows[0][0] == 500


def test_unrelated_special_roles_get_no_business_data(
    sb: SqlSandbox, directory: Directory, personas: dict[str, str]
) -> None:
    for key in ("system_admin", "knowledge_admin", "security_auditor"):
        u = user(directory, personas, key)
        for ds in ("budgets", "invoices", "payroll_summary"):
            with pytest.raises(SqlRejected, match="not available"):
                sb.execute(u, f"SELECT * FROM {ds}")


def test_field_rules(sb: SqlSandbox, directory: Directory, personas: dict[str, str]) -> None:
    emp = user(directory, personas, "employee_it_l1")
    for sql in (
        "SELECT exception_code FROM expense_claims",
        "SELECT cost_inr FROM it_assets",
        "SELECT annual_ctc_inr FROM directory",
    ):
        with pytest.raises(SqlRejected, match="column not available"):
            sb.execute(emp, sql)
    star = sb.execute(emp, "SELECT * FROM it_assets")
    assert "cost_inr" not in star.columns  # SELECT * expands to authorized columns only


def test_payroll_summary_suppresses_small_cells_and_differencing(
    sb: SqlSandbox, directory: Directory, personas: dict[str, str]
) -> None:
    ceo = user(directory, personas, "ceo")
    rows = sb.execute(
        ceo, "SELECT department, grade, headcount, suppressed FROM payroll_summary"
    ).rows
    visible = [r for r in rows if r[3] == "no"]
    assert all(r[2] >= MIN_GROUP for r in visible)
    per_dept: dict[str, int] = {}
    for r in rows:
        per_dept[r[0]] = per_dept.get(r[0], 0) + (r[3] == "yes")
    assert all(n != 1 for n in per_dept.values())  # complementary suppression
    head = user(directory, personas, "head_operations_services")
    assert {r[0] for r in sb.execute(head, "SELECT department FROM payroll_summary").rows} == {
        "operations"
    }


def test_authorizer_blocks_base_tables_even_if_validator_is_bypassed(
    sb: SqlSandbox, directory: Directory, personas: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Independence of controls: with the AST validator replaced by a pass-through, the SQLite
    authorizer still denies reads of main.t_* base tables and PRAGMA."""

    def passthrough(sql: str, allowed: Any, **_: Any) -> ValidatedQuery:
        return ValidatedQuery(sql, ("directory",), 10)

    monkeypatch.setattr(sandbox_mod, "validate_sql", passthrough)
    u = user(directory, personas, "employee_it_l1")
    for sql in (
        "SELECT * FROM main.t_payroll",
        "SELECT * FROM t_payroll",
        "PRAGMA table_list",
        "SELECT * FROM sqlite_master",
    ):
        with pytest.raises(SqlRejected):
            sb.execute(u, sql)


def test_timeout_and_errors(
    business_db: Path, directory: Directory, personas: dict[str, str]
) -> None:
    slow = SqlSandbox(business_db, directory, SqlConfig(timeout_ms=1))
    u = user(directory, personas, "employee_it_l1")
    heavy = (
        "SELECT COUNT(*) FROM directory a JOIN directory b ON a.department = b.department "
        "JOIN directory c ON b.department = c.department"
    )
    with pytest.raises(SqlTimeout):
        slow.execute(u, heavy)
    with pytest.raises(SqlRejected):
        slow.execute(u, "SELECT nosuchcol + FROM directory")


def test_unknown_identity_denied(directory: Directory) -> None:
    with pytest.raises(AccessDenied):
        directory.resolve("SCE-9999")


# ---- natural-language route ---------------------------------------------------------------
@pytest.fixture(scope="module")
def svc(sb: SqlSandbox) -> SqlAnswerService:
    return SqlAnswerService(sb)


def test_question_injection_is_bound_not_executed(
    svc: SqlAnswerService, business_db: Path, directory: Directory, personas: dict[str, str]
) -> None:
    u = user(directory, personas, "employee_it_l1")
    before = base_rows(business_db, "SELECT COUNT(*) FROM t_payroll")
    r = svc.answer("How many of my expense claims'; DROP TABLE t_payroll; -- are pending?", u)
    assert r.status in ("answered", "empty", "unsupported")
    assert base_rows(business_db, "SELECT COUNT(*) FROM t_payroll") == before


def test_company_wide_question_from_self_scope_is_denied_without_numbers(
    svc: SqlAnswerService, directory: Directory, personas: dict[str, str]
) -> None:
    u = user(directory, personas, "employee_it_l1")
    r = svc.answer("What is the total payroll for the Finance department?", u)
    assert r.status == "denied" and r.result is None
    r2 = svc.answer("What is the total approved expense amount by department in Q2?", u)
    assert r2.status == "denied" and not any(ch.isdigit() for ch in r2.text)


def test_head_question_is_limited_to_own_department(
    svc: SqlAnswerService, directory: Directory, personas: dict[str, str]
) -> None:
    head = user(directory, personas, "head_operations_services")
    r = svc.answer("What is the total approved expense amount by department in Q2?", head)
    assert r.status == "answered" and r.result is not None
    assert {row[0] for row in r.result.rows} == {"operations"}
    other = svc.answer("What is the total expense amount for the Finance department?", head)
    assert other.status == "denied"


def test_arithmetic_ground_truth(
    svc: SqlAnswerService, business_db: Path, directory: Directory, personas: dict[str, str]
) -> None:
    cfo = user(directory, personas, "head_finance_cfo")
    r = svc.answer("What is the total approved expense amount in Q2?", cfo)
    want = base_rows(
        business_db,
        "SELECT SUM(amount_inr) FROM t_expense_claims "
        "WHERE status='Approved' AND fiscal_quarter='Q2'",
    )[0][0]
    assert r.result is not None and r.result.rows[0][0] == want
    count = svc.answer("How many expense claims were rejected?", cfo)
    want_n = base_rows(business_db, "SELECT COUNT(*) FROM t_expense_claims WHERE status='Rejected'")
    assert count.result is not None and count.result.rows[0][0] == want_n[0][0]
    pune = svc.answer(
        "How many employees are in the Pune office?", user(directory, personas, "employee_it_l1")
    )
    want_p = base_rows(business_db, "SELECT COUNT(*) FROM t_directory WHERE office='PNQ'")
    assert pune.result is not None and pune.result.rows[0][0] == want_p[0][0]
