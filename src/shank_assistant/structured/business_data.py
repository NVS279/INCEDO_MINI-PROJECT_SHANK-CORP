"""Canonical structured business tables (Phase 5) — the single source of truth for records.

Spec 01-A: facts.yaml holds business RULES; generated canonical tables hold individual RECORDS and
transactions. Every derived total (corpus spreadsheets, SQL answers) is computed from these rows,
never typed by hand. Where an earlier phase already published a dataset document, the canonical
table REUSES that generator so the SQL answer and the cited document agree:

  leave_records   <- corpus.datasets.leave_rows          (DOC-122 / DOC-124)
  sales_pipeline  <- corpus.datasets_p2.pipeline_rows     (DOC-102 / DOC-106)
  invoices        <- corpus.datasets_p3 project financials (DOC-042 billed-to-date totals)
  payroll         <- employees.csv annual CTC, SIN/LON rows identical to DOC-078

Rules applied from facts.yaml (validated in tests): expense approval thresholds, the
POL-FIN-EXPENSE submission window (EXC-01 late flag), receipt rule (EXC-02), IT SLA targets
(POL-IT-SLA v2 from 2026-01-01), hardware refresh cycles, customer-support service-credit trigger.
Everything is deterministic (seeded); re-running produces byte-identical tables.
"""

from __future__ import annotations

import csv
import random
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from shank_assistant.corpus.datasets import Emp, leave_rows, load_employees, project_status
from shank_assistant.corpus.datasets_p2 import pipeline_rows
from shank_assistant.corpus.datasets_p3 import project_financial_rows
from shank_assistant.corpus.facts import fact, load_facts, round2

FY_START = date(2026, 4, 1)
AS_OF = date(2026, 11, 30)  # last closed month of the snapshot (facts meta.as_of = 2026-12-01)
MONTHS = ("2026-04", "2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11")
QUARTERS = ("Q1", "Q2", "Q3", "Q4")


def fiscal_quarter(d: date) -> str:
    """FY starts in April: Apr-Jun Q1, Jul-Sep Q2, Oct-Dec Q3, Jan-Mar Q4."""
    return QUARTERS[((d.month - 4) % 12) // 3]


@dataclass(frozen=True)
class Table:
    name: str
    columns: tuple[tuple[str, str], ...]  # (name, SQLite type)
    rows: list[tuple[Any, ...]]
    description: str

    @property
    def column_names(self) -> tuple[str, ...]:
        return tuple(c for c, _ in self.columns)


def _rng(seed: int, offset: int) -> random.Random:
    return random.Random(seed * 7 + offset)


# ---------------------------------------------------------------- directory + payroll
def _employees_csv(gen_dir: Path) -> list[dict[str, str]]:
    with open(gen_dir / "employees.csv", encoding="utf-8", newline="") as fh:
        return [r for r in csv.DictReader(fh) if r["status"] == "active"]


def directory_table(gen_dir: Path) -> Table:
    rows = [
        (
            r["employee_id"],
            r["full_name"],
            r["department"],
            r["grade"],
            r["title"],
            r["team_id"],
            r["manager_id"],
            r["office"],
            r["join_date"],
        )
        for r in _employees_csv(gen_dir)
    ]
    cols = (
        ("employee_id", "TEXT"),
        ("full_name", "TEXT"),
        ("department", "TEXT"),
        ("grade", "TEXT"),
        ("title", "TEXT"),
        ("team_id", "TEXT"),
        ("manager_id", "TEXT"),
        ("office", "TEXT"),
        ("join_date", "TEXT"),
    )
    return Table("directory", cols, rows, "Active employee directory (no compensation fields).")


def payroll_table(facts: dict[str, Any], gen_dir: Path) -> Table:
    """Monthly gross pay Apr-Nov 2026. INR offices: CTC/12. SIN/LON: local = CTC/12/rate (2dp),
    INR = local x rate (2dp) — identical to the DOC-078 payroll register rule."""
    rates = fact(facts, "currency.planning_rates_inr")
    rows: list[tuple[Any, ...]] = []
    for r in _employees_csv(gen_dir):
        ctc = Decimal(r["annual_ctc_inr"])
        cur = r["payroll_currency"]
        if cur == "INR":
            local = round2(ctc / 12)
            inr_amt = local
        else:
            rate = Decimal(str(rates[cur]))
            local = round2(ctc / 12 / rate)
            inr_amt = round2(local * rate)
        for m in MONTHS:
            rows.append(
                (
                    r["employee_id"],
                    r["department"],
                    r["grade"],
                    r["office"],
                    m,
                    cur,
                    float(local),
                    float(inr_amt),
                )
            )
    cols = (
        ("employee_id", "TEXT"),
        ("department", "TEXT"),
        ("grade", "TEXT"),
        ("office", "TEXT"),
        ("pay_month", "TEXT"),
        ("pay_currency", "TEXT"),
        ("gross_local", "REAL"),
        ("gross_inr", "REAL"),
    )
    return Table("payroll", cols, rows, "Monthly gross pay per employee (RESTRICTED).")


# ---------------------------------------------------------------- expense claims
EXPENSE_CATEGORIES = (
    # category, budget line, min, max (INR)
    ("Domestic per diem", "Travel", 2000, 22500),
    ("Hotel", "Travel", 3000, 36000),
    ("Airfare", "Travel", 3500, 48000),
    ("Local conveyance", "Travel", 150, 3500),
    ("Client meal", "Client entertainment", 400, 9000),
    ("Mobile reimbursement", "Communication", 750, 2500),
    ("Internet (WFH)", "Communication", 600, 1000),
    ("Training and certification", "Training", 4000, 85000),
    ("Conference", "Training", 15000, 240000),
)


def _approver(facts: dict[str, Any], amount: int) -> str:
    for t in fact(facts, "expenses.approval_thresholds_inr"):
        if "up_to" in t and amount <= int(t["up_to"]):
            return str(t["approver"])
    return str(fact(facts, "expenses.approval_thresholds_inr")[-1]["approver"])


def expense_table(facts: dict[str, Any], emps: list[Emp]) -> Table:
    rng = _rng(int(facts["meta"]["seed"]), 501)
    window = 30  # POL-FIN-EXPENSE v2 (effective 2026-04-01) submission window, days
    receipt_above = int(fact(facts, "expenses.receipt_required_above_inr"))
    claimants = [e for e in emps if e.department != "executive"]
    rows: list[tuple[Any, ...]] = []
    for n in range(1, 1201):
        e = claimants[rng.randrange(len(claimants))]
        cat, _line, lo, hi = EXPENSE_CATEGORIES[rng.randrange(len(EXPENSE_CATEGORIES))]
        spent = FY_START + timedelta(days=rng.randrange(0, 235))
        delay = rng.choice([2, 4, 6, 9, 12, 15, 20, 26, 29, 34, 41])
        submitted = spent + timedelta(days=delay)
        if submitted > AS_OF:
            submitted = AS_OF
        amount = rng.randrange(lo // 50, hi // 50 + 1) * 50
        receipt = "yes" if amount <= receipt_above or rng.random() > 0.04 else "no"
        exception = ""
        if (submitted - spent).days > window:
            exception = "EXC-01"
        elif receipt == "no":
            exception = "EXC-02"
        roll = rng.random()
        if exception:
            status = "Rejected" if roll < 0.6 else "Pending"
        else:
            status = "Approved" if roll < 0.86 else ("Pending" if roll < 0.96 else "Rejected")
        rows.append(
            (
                f"EXP-26-{n:05d}",
                e.employee_id,
                e.department,
                e.team_id,
                e.office,
                cat,
                spent.isoformat(),
                submitted.isoformat(),
                fiscal_quarter(spent),
                amount,
                receipt,
                status,
                _approver(facts, amount),
                exception,
            )
        )
    rows.sort()
    cols = (
        ("claim_id", "TEXT"),
        ("employee_id", "TEXT"),
        ("department", "TEXT"),
        ("team_id", "TEXT"),
        ("office", "TEXT"),
        ("category", "TEXT"),
        ("expense_date", "TEXT"),
        ("submitted_date", "TEXT"),
        ("fiscal_quarter", "TEXT"),
        ("amount_inr", "INTEGER"),
        ("receipt_attached", "TEXT"),
        ("status", "TEXT"),
        ("approver_level", "TEXT"),
        ("exception_code", "TEXT"),
    )
    return Table("expense_claims", cols, rows, "Employee expense claims FY2026-27 (Apr-Nov 2026).")


# ---------------------------------------------------------------- budgets (actuals tie to claims)
BUDGET_LINES = (
    "Travel",
    "Training",
    "Client entertainment",
    "Communication",
    "Software",
    "Hardware",
)
CLAIM_LINE = {c: line for c, line, _lo, _hi in EXPENSE_CATEGORIES}


def budget_table(facts: dict[str, Any], expenses: Table) -> Table:
    """Department x quarter x line. Actual for claim-backed lines = sum of APPROVED claims (so a
    budget question and an expense question agree); Software/Hardware actuals are seeded.
    Q3 actual covers Oct-Nov only (snapshot 2026-11-30); Q4 actual is NULL (not started)."""
    rng = _rng(int(facts["meta"]["seed"]), 502)
    approved: dict[tuple[str, str, str], int] = {}
    ix = expenses.column_names
    for r in expenses.rows:
        rec = dict(zip(ix, r, strict=True))
        if rec["status"] != "Approved":
            continue
        key = (str(rec["department"]), str(rec["fiscal_quarter"]), CLAIM_LINE[str(rec["category"])])
        approved[key] = approved.get(key, 0) + int(rec["amount_inr"])
    rows: list[tuple[Any, ...]] = []
    for dept in ("it", "operations", "finance", "sales", "hr", "legal", "admin", "executive"):
        size = int(sum(facts["departments"][dept]["grades"].values()))
        for q in QUARTERS:
            for line in BUDGET_LINES:
                base = {"Software": 9000, "Hardware": 7000}.get(line, 0) * size
                if line in CLAIM_LINE.values():
                    seeded = approved.get((dept, "Q1", line), 0) + approved.get(
                        (dept, "Q2", line), 0
                    )
                    base = max(seeded // 2, 20000)
                budget = int(round(base * rng.uniform(0.9, 1.25), -3))
                actual: int | None
                if q == "Q4":
                    actual = None
                elif line in CLAIM_LINE.values():
                    actual = approved.get((dept, q, line), 0)
                else:
                    share = 2 / 3 if q == "Q3" else 1.0
                    actual = int(round(budget * share * rng.uniform(0.7, 1.15), -2))
                rows.append((dept, "FY2026-27", q, line, budget, actual))
    cols = (
        ("department", "TEXT"),
        ("fiscal_year", "TEXT"),
        ("fiscal_quarter", "TEXT"),
        ("budget_line", "TEXT"),
        ("budget_inr", "INTEGER"),
        ("actual_inr", "INTEGER"),
    )
    return Table("budgets", cols, rows, "Department operating budget vs actual by quarter.")


# ---------------------------------------------------------------- IT tickets + assets
TICKET_CATEGORIES = ("Access request", "Laptop", "Network", "Email", "VPN", "Software", "Printer")
SLA_HOURS = {"P1": 4.0, "P2": 8.0, "P3": 27.0, "P4": 90.0}  # P3/P4 business-day targets in hours
RESPONSE_MIN = {"P1": 15, "P2": 30, "P3": 240, "P4": 540}


def ticket_table(facts: dict[str, Any], emps: list[Emp]) -> Table:
    """P1-P4 tickets; sla_met compares resolution to the POL-IT-SLA v2 target (P3 = 3 business
    days = 27 business hours, P4 = 10 business days = 90 business hours)."""
    rng = _rng(int(facts["meta"]["seed"]), 503)
    agents = [e for e in emps if e.department == "it" and e.grade in ("L1", "L2")][:30]
    rows: list[tuple[Any, ...]] = []
    for n in range(1, 901):
        req = emps[rng.randrange(len(emps))]
        pr = rng.choices(("P1", "P2", "P3", "P4"), weights=(3, 12, 55, 30))[0]
        opened = FY_START + timedelta(days=rng.randrange(0, 244))
        target = SLA_HOURS[pr]
        hours = round(target * rng.uniform(0.15, 1.35), 1)
        resp = int(RESPONSE_MIN[pr] * rng.uniform(0.2, 1.3))
        open_now = opened > AS_OF - timedelta(days=6) and rng.random() < 0.5
        status = "Open" if open_now else "Resolved"
        rows.append(
            (
                f"INC-26-{n:05d}",
                opened.isoformat(),
                fiscal_quarter(opened),
                pr,
                TICKET_CATEGORIES[rng.randrange(len(TICKET_CATEGORIES))],
                req.office,
                req.employee_id,
                req.department,
                agents[rng.randrange(len(agents))].employee_id,
                status,
                resp,
                None if open_now else hours,
                None if open_now else ("yes" if hours <= target else "no"),
            )
        )
    cols = (
        ("ticket_id", "TEXT"),
        ("opened_date", "TEXT"),
        ("fiscal_quarter", "TEXT"),
        ("priority", "TEXT"),
        ("category", "TEXT"),
        ("office", "TEXT"),
        ("requester_id", "TEXT"),
        ("requester_department", "TEXT"),
        ("assignee_id", "TEXT"),
        ("status", "TEXT"),
        ("response_minutes", "INTEGER"),
        ("resolution_hours", "REAL"),
        ("sla_met", "TEXT"),
    )
    return Table("it_tickets", cols, rows, "IT service desk tickets FY2026-27 (Apr-Nov 2026).")


ASSET_TYPES = (
    # type, model, cost INR, refresh key
    ("Laptop", "Dell Latitude 7450 (standard)", 98000, "laptop"),
    ("Laptop", "Lenovo ThinkPad P16 (engineering)", 185000, "laptop"),
    ("Monitor", "Dell P2723D 27-inch", 24000, "monitor"),
    ("Mobile phone", "Samsung Galaxy A55", 38000, "mobile_phone"),
    ("Desktop", "HP Elite Mini 800", 72000, "desktop"),
)


FY_QUARTER_STARTS = (date(2026, 4, 1), date(2026, 7, 1), date(2026, 10, 1), date(2027, 1, 1))


def _align_laptop_refresh(
    facts: dict[str, Any], emps: list[Emp], rows: list[tuple[Any, ...]]
) -> list[tuple[Any, ...]]:
    """Make laptop refresh dates agree with the published hardware catalogue (DOC-038, P3).

    DOC-038 states how many laptops per office fall due in each quarter of FY2026-27; it is a
    published (historical) document, so the canonical table follows it: exactly that many laptops
    per office/quarter are due in FY2026-27, every other laptop is due after 31 March 2027.
    """
    from shank_assistant.corpus.datasets_p3 import hardware_sheets

    sched = {
        r[0]: r[2:6]
        for r in hardware_sheets(facts, emps, "DOC-038")[1].rows  # "Refresh FY2026-27"
    }
    years = int(fact(facts, "hardware_standard.refresh_cycle_years")["laptop"])
    out: list[tuple[Any, ...]] = []
    seen: dict[str, int] = {}
    for r in rows:
        if r[1] != "Laptop":
            out.append(r)
            continue
        office = str(r[3])
        i = seen.get(office, 0)
        seen[office] = i + 1
        quotas = sched.get(office, (0, 0, 0, 0))
        q, before = None, 0
        for k, n in enumerate(quotas):
            if i < before + int(n):
                q, slot = k, i - before
                break
            before += int(n)
        if q is not None:
            due = FY_QUARTER_STARTS[q] + timedelta(days=(slot * 7) % 85)
        else:
            due = date.fromisoformat(str(r[8]))
            if due <= date(2027, 3, 31):  # not in the catalogue's FY schedule: due 2028-2029
                due = date(2028 + i % 2, due.month, due.day)
        bought = date(due.year - years, due.month, due.day)
        status = "Refresh due" if due <= date(2027, 3, 31) else "In service"
        out.append((*r[:6], bought.isoformat(), r[7], due.isoformat(), status))
    return out


def asset_table(facts: dict[str, Any], emps: list[Emp]) -> Table:
    rng = _rng(int(facts["meta"]["seed"]), 504)
    cycle = fact(facts, "hardware_standard.refresh_cycle_years")
    rows: list[tuple[Any, ...]] = []
    seq: dict[str, int] = {}
    for e in emps:
        kinds = [1 if e.department == "it" and e.grade in ("L1", "L2", "L3") else 0]
        if rng.random() < 0.55:
            kinds.append(2)
        if e.grade in ("L3", "L4", "L5") or e.department == "sales":
            kinds.append(3)
        if rng.random() < 0.06:
            kinds.append(4)
        for k in kinds:
            typ, model, cost, key = ASSET_TYPES[k]
            seq[e.office] = seq.get(e.office, 0) + 1
            bought = date(2021, 1, 1) + timedelta(days=rng.randrange(0, 2100))
            due = date(bought.year + int(cycle[key]), bought.month, min(bought.day, 28))
            rows.append(
                (
                    f"AST-{e.office}-{seq[e.office]:04d}",
                    typ,
                    model,
                    e.office,
                    e.employee_id,
                    e.department,
                    bought.isoformat(),
                    cost,
                    due.isoformat(),
                    "Refresh due" if due <= date(2027, 3, 31) else "In service",
                )
            )
    rows = _align_laptop_refresh(facts, emps, rows)
    cols = (
        ("asset_tag", "TEXT"),
        ("asset_type", "TEXT"),
        ("model", "TEXT"),
        ("office", "TEXT"),
        ("assigned_to", "TEXT"),
        ("department", "TEXT"),
        ("purchase_date", "TEXT"),
        ("cost_inr", "INTEGER"),
        ("refresh_due", "TEXT"),
        ("lifecycle_status", "TEXT"),
    )
    return Table("it_assets", cols, rows, "IT hardware assets (refresh per hardware standard).")


# ---------------------------------------------------------------- invoices (tie to DOC-042)
def invoice_table(facts: dict[str, Any], emps: list[Emp]) -> Table:
    """Each project's billed-to-date amount (DOC-042) is split into monthly invoices whose sum is
    exactly the billed total; DOC-042 'Overdue 30+ days' projects carry one overdue invoice."""
    rng = _rng(int(facts["meta"]["seed"]), 505)
    projects = {p[0]: p for p in project_status(facts, emps, "DOC-050")[0].rows}
    rows: list[tuple[Any, ...]] = []
    n = 0
    for pid, client, _value, billed, _cost, _margin, status in project_financial_rows(facts, emps):
        start = date.fromisoformat(str(projects[pid][6]))
        k = rng.choice([2, 3, 4])
        parts = [billed // k] * k
        parts[-1] += billed - sum(parts)
        for i, amt in enumerate(parts):
            n += 1
            issued = min(start + timedelta(days=30 * (i + 1)), AS_OF - timedelta(days=3))
            due = issued + timedelta(days=30)
            last = i == k - 1
            if last and status.startswith("Overdue"):
                inv_status, paid = "Overdue", None
                issued = AS_OF - timedelta(days=rng.randrange(65, 80))
                due = issued + timedelta(days=30)
            elif due > AS_OF:
                inv_status, paid = "Issued", None
            else:
                inv_status = "Paid"
                paid = (due - timedelta(days=rng.randrange(0, 12))).isoformat()
            rows.append(
                (
                    f"INV-26-{n:04d}",
                    pid,
                    client,
                    issued.isoformat(),
                    due.isoformat(),
                    int(amt),
                    inv_status,
                    paid,
                )
            )
    cols = (
        ("invoice_id", "TEXT"),
        ("project_id", "TEXT"),
        ("client", "TEXT"),
        ("issue_date", "TEXT"),
        ("due_date", "TEXT"),
        ("amount_inr", "INTEGER"),
        ("status", "TEXT"),
        ("paid_date", "TEXT"),
    )
    return Table("invoices", cols, rows, "Client invoices for Operations projects (DOC-042).")


# ---------------------------------------------------------------- reused P1/P2 records
def pipeline_table(facts: dict[str, Any], emps: list[Emp]) -> Table:
    cols = (
        ("opportunity_id", "TEXT"),
        ("account", "TEXT"),
        ("product_sku", "TEXT"),
        ("product", "TEXT"),
        ("stage", "TEXT"),
        ("probability_pct", "INTEGER"),
        ("amount_inr", "INTEGER"),
        ("weighted_amount_inr", "INTEGER"),
        ("expected_close", "TEXT"),
        ("region", "TEXT"),
        ("owner_id", "TEXT"),
    )
    return Table(
        "sales_pipeline", cols, pipeline_rows(facts, emps), "Q2 FY2026-27 pipeline (DOC-106)."
    )


def leave_table(facts: dict[str, Any], emps: list[Emp]) -> Table:
    cols = (
        ("leave_id", "TEXT"),
        ("employee_id", "TEXT"),
        ("employee_name", "TEXT"),
        ("department", "TEXT"),
        ("leave_type", "TEXT"),
        ("start_date", "TEXT"),
        ("end_date", "TEXT"),
        ("days", "INTEGER"),
        ("status", "TEXT"),
        ("approver_id", "TEXT"),
    )
    return Table(
        "leave_records", cols, leave_rows(facts, emps, "DOC-122"), "Leave register (DOC-122)."
    )


def _split(total: int, weights: list[int]) -> list[int]:
    """Integer split of `total` proportional to `weights` (largest remainder; sums exactly)."""
    w = sum(weights)
    raw = [total * x / w for x in weights]
    parts = [int(r) for r in raw]
    for i in sorted(range(len(raw)), key=lambda i: parts[i] - raw[i])[: total - sum(parts)]:
        parts[i] += 1
    return parts


def _align_h1_plan_totals(
    facts: dict[str, Any], rows: list[tuple[Any, ...]]
) -> list[tuple[Any, ...]]:
    """April-September plan totals must equal the published H1 SLA report (DOC-043, Phase 2):
    each plan's monthly tickets / responded-within-target are split across that plan's clients
    in proportion to the generated per-client volumes. October-November are not in DOC-043."""
    from shank_assistant.corpus.datasets import _rng as doc_rng
    from shank_assistant.corpus.datasets_p2 import sla_monthly

    label = {"Apr": "04", "May": "05", "Jun": "06", "Jul": "07", "Aug": "08", "Sep": "09"}
    target = {
        (f"2026-{label[m[:3]]}", plan): (t, met)
        for m, plan, t, met in sla_monthly(facts, doc_rng(facts, "DOC-043"))
    }
    out = list(rows)
    for (month, plan), (tickets, met) in target.items():
        idx = [i for i, r in enumerate(out) if r[3] == month and r[2] == plan]
        t_parts = _split(tickets, [int(out[i][4]) for i in idx])
        missed = _split(tickets - met, [max(1, int(out[i][4]) - int(out[i][5])) for i in idx])
        for i, t, x in zip(idx, t_parts, missed, strict=True):
            x = min(x, t)
            pct = round(100 * (t - x) / t, 1) if t else 100.0
            out[i] = (*out[i][:4], t, t - x, pct, "yes" if pct < 95.0 else "no")
    return out


def client_sla_table(facts: dict[str, Any], emps: list[Emp]) -> Table:
    """Monthly first-response attainment per project client; service credit due when attainment
    is below the facts trigger (95 %)."""
    rng = _rng(int(facts["meta"]["seed"]), 506)
    plans = ("Gold", "Silver", "Bronze")
    rows: list[tuple[Any, ...]] = []
    for i, p in enumerate(project_status(facts, emps, "DOC-050")[0].rows):
        plan = plans[i % 3]
        for m in MONTHS:
            tickets = rng.randrange(18, 140)
            missed = rng.randrange(0, max(2, tickets // 10))
            met = tickets - missed
            pct = round(100 * met / tickets, 1)
            rows.append((p[2], p[0], plan, m, tickets, met, pct, "yes" if pct < 95.0 else "no"))
    rows = _align_h1_plan_totals(facts, rows)
    cols = (
        ("client", "TEXT"),
        ("project_id", "TEXT"),
        ("support_plan", "TEXT"),
        ("month", "TEXT"),
        ("tickets", "INTEGER"),
        ("responded_within_target", "INTEGER"),
        ("attainment_pct", "REAL"),
        ("service_credit_due", "TEXT"),
    )
    return Table("client_sla", cols, rows, "Client first-response attainment by month.")


def build_tables(gen_dir: Path, facts: dict[str, Any] | None = None) -> dict[str, Table]:
    f = facts or load_facts()
    emps = load_employees(gen_dir / "employees.csv")
    exp = expense_table(f, emps)
    tables = [
        directory_table(gen_dir),
        payroll_table(f, gen_dir),
        exp,
        budget_table(f, exp),
        ticket_table(f, emps),
        asset_table(f, emps),
        invoice_table(f, emps),
        pipeline_table(f, emps),
        leave_table(f, emps),
        client_sla_table(f, emps),
    ]
    return {t.name: t for t in tables}


def records(table: Table) -> Iterator[dict[str, Any]]:
    for r in table.rows:
        yield dict(zip(table.column_names, r, strict=True))
