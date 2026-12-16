"""AST validator: only the tested single-SELECT subset passes (spec 02-D)."""

from __future__ import annotations

import pytest

from shank_assistant.sql.validator import SqlRejected, validate_sql

ALLOWED = {
    "expense_claims": ("claim_id", "employee_id", "department", "amount_inr", "status"),
    "directory": ("employee_id", "full_name", "department", "manager_id"),
}


def ok(sql: str, placeholders: bool = False) -> str:
    return validate_sql(
        sql, ALLOWED, max_rows=50, max_joins=2, max_chars=2000, allow_placeholders=placeholders
    ).sql


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT department, SUM(amount_inr) AS t FROM expense_claims GROUP BY department",
        "SELECT COUNT(*) FROM expense_claims WHERE status = 'Approved' AND amount_inr > 1000",
        "SELECT e.claim_id, d.full_name FROM expense_claims e "
        "JOIN directory d ON e.employee_id = d.employee_id",
        "SELECT a.full_name, b.full_name FROM directory a LEFT JOIN directory b "
        "ON a.manager_id = b.employee_id",
        "SELECT ROUND(AVG(amount_inr), 2) FROM expense_claims;",
    ],
)
def test_allowed_subset(sql: str) -> None:
    assert ok(sql).upper().startswith("SELECT")


@pytest.mark.parametrize(
    ("sql", "why"),
    [
        ("INSERT INTO expense_claims VALUES (1)", "single SELECT"),
        ("DROP TABLE expense_claims", "single SELECT"),
        ("UPDATE expense_claims SET amount_inr = 0", "single SELECT"),
        ("PRAGMA table_info(expense_claims)", "single SELECT"),
        ("ATTACH 'x.db' AS x", "parsed"),
        ("SELECT 1 FROM directory; SELECT 2 FROM directory", "multiple statements"),
        ("SELECT * FROM directory -- hi", "comments"),
        ("SELECT * FROM directory /* x */", "comments"),
        (
            "SELECT * FROM directory WHERE employee_id IN (SELECT employee_id FROM directory)",
            "Subquery",
        ),
        ("WITH c AS (SELECT 1) SELECT * FROM c", "With"),
        ("SELECT employee_id FROM directory UNION SELECT claim_id FROM expense_claims", "SELECT"),
        ("SELECT ROW_NUMBER() OVER () FROM directory", "not allowed"),
        ("SELECT * FROM directory CROSS JOIN expense_claims", "JOIN"),
        ("SELECT * FROM directory, expense_claims", "JOIN"),
        ("SELECT * FROM directory a JOIN directory b ON 1 = 1", "equate"),
        ("SELECT * FROM main.t_payroll", "schema-qualified"),
        ("SELECT * FROM payroll", "dataset not available"),
        ("SELECT annual_ctc_inr FROM directory", "column not available"),
        ("SELECT load_extension('evil') FROM directory", "function not allowed"),
        ("SELECT random() FROM directory", "not allowed"),
        ("SELECT * FROM directory WHERE employee_id = ?", "placeholders"),
        ("SELECT * FROM directory LIMIT x", "LIMIT|not available"),
    ],
)
def test_rejected(sql: str, why: str) -> None:
    with pytest.raises(SqlRejected, match=why):
        ok(sql)


def test_limit_is_forced_and_clamped() -> None:
    assert ok("SELECT * FROM directory").endswith("LIMIT 51")
    assert ok("SELECT * FROM directory LIMIT 100000").endswith("LIMIT 51")
    assert ok("SELECT * FROM directory LIMIT 5").endswith("LIMIT 6")


def test_placeholders_only_for_trusted_templates() -> None:
    assert "?" in ok("SELECT * FROM directory WHERE employee_id = ?", placeholders=True)


def test_too_many_joins_and_length() -> None:
    three = (
        "SELECT * FROM directory a JOIN directory b ON a.manager_id = b.employee_id "
        "JOIN directory c ON b.manager_id = c.employee_id "
        "JOIN directory d ON c.manager_id = d.employee_id"
    )
    with pytest.raises(SqlRejected, match="too many joins"):
        ok(three)
    with pytest.raises(SqlRejected, match="too long"):
        ok("SELECT * FROM directory WHERE full_name = '" + "x" * 3000 + "'")
