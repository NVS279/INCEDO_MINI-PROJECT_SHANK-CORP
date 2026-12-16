"""Canonical business tables: deterministic, consistent with facts rules and with the corpus
documents that publish the same records (spec 01-A: no manual duplicate values)."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from shank_assistant.corpus.datasets import leave_rows, load_employees
from shank_assistant.corpus.datasets_p2 import payroll_rows
from shank_assistant.corpus.datasets_p3 import project_financial_rows
from shank_assistant.corpus.facts import load_facts
from shank_assistant.sql.store import payroll_summary, snapshot_id
from shank_assistant.structured.business_data import (
    CLAIM_LINE,
    SLA_HOURS,
    build_tables,
    records,
)


def test_deterministic(generated_dir: Path) -> None:
    assert snapshot_id(build_tables(generated_dir)) == snapshot_id(build_tables(generated_dir))


def test_reused_generators_match_published_documents(generated_dir: Path) -> None:
    facts = load_facts()
    t = build_tables(generated_dir, facts)
    emps = load_employees(generated_dir / "employees.csv")
    assert t["leave_records"].rows == leave_rows(facts, emps, "DOC-122")
    doc078 = {r[0]: r[8] for r in payroll_rows(facts, generated_dir)}  # INR column of DOC-078
    nov = {
        r["employee_id"]: f"{r['gross_inr']:.2f}"
        for r in records(t["payroll"])
        if r["pay_month"] == "2026-11" and r["office"] in ("SIN", "LON")
    }
    assert nov == doc078
    billed = {r[0]: r[3] for r in project_financial_rows(facts, emps)}  # DOC-042 billed to date
    inv: dict[str, int] = defaultdict(int)
    for r in records(t["invoices"]):
        inv[str(r["project_id"])] += int(r["amount_inr"])
    assert dict(inv) == billed


def test_rules_from_facts(generated_dir: Path) -> None:
    facts = load_facts()
    t = build_tables(generated_dir, facts)
    thresholds = facts["expenses"]["approval_thresholds_inr"]
    from datetime import date

    for r in records(t["expense_claims"]):
        delay = (
            date.fromisoformat(r["submitted_date"]) - date.fromisoformat(r["expense_date"])
        ).days
        assert (r["exception_code"] == "EXC-01") == (delay > 30)  # POL-FIN-EXPENSE v2 window
        amt = int(r["amount_inr"])
        want = next(
            (x["approver"] for x in thresholds if "up_to" in x and amt <= x["up_to"]),
            thresholds[-1]["approver"],
        )
        assert r["approver_level"] == want
    p2 = facts["it_service"]["sla"]["P2"][0]
    assert p2["resolution"] == "8 hours" and SLA_HOURS["P2"] == 8.0
    assert facts["it_service"]["sla"]["P1"]["resolution"] == "4 hours" and SLA_HOURS["P1"] == 4.0
    for r in records(t["it_tickets"]):
        if r["resolution_hours"] is not None:
            assert (r["sla_met"] == "yes") == (r["resolution_hours"] <= SLA_HOURS[r["priority"]])


def test_budget_actuals_tie_to_approved_claims(generated_dir: Path) -> None:
    t = build_tables(generated_dir)
    approved: dict[tuple[Any, ...], int] = defaultdict(int)
    for r in records(t["expense_claims"]):
        if r["status"] == "Approved":
            approved[(r["department"], r["fiscal_quarter"], CLAIM_LINE[r["category"]])] += r[
                "amount_inr"
            ]
    for r in records(t["budgets"]):
        if r["budget_line"] in CLAIM_LINE.values() and r["fiscal_quarter"] != "Q4":
            key = (r["department"], r["fiscal_quarter"], r["budget_line"])
            assert r["actual_inr"] == approved.get(key, 0)
        if r["fiscal_quarter"] == "Q4":
            assert r["actual_inr"] is None


def test_payroll_summary_totals(generated_dir: Path) -> None:
    t = build_tables(generated_dir)
    s = payroll_summary(t["payroll"])
    visible = [r for r in records(s) if r["suppressed"] == "no"]
    nov = [r for r in records(t["payroll"]) if r["pay_month"] == "2026-11"]
    for v in visible:
        cell = [
            r["gross_inr"]
            for r in nov
            if r["department"] == v["department"] and r["grade"] == v["grade"]
        ]
        assert v["headcount"] == len(cell)
        assert abs(v["total_monthly_gross_inr"] - round(sum(cell), 2)) < 0.01
