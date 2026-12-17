"""Structured ("python" source) Phase 2 documents: payroll, sales pipeline, SLA report, board pack.

Same rules as `datasets.py`: deterministic (seed = facts.meta.seed + document number), foreign
keys come from the seeded employee directory, and every total is computed from the rounded rows
so validators/evaluation can recompute it. Multi-currency payroll follows facts.currency
.conversion_rule (convert per line, round half-up to 2 dp, then sum) - trap T08.
"""

from __future__ import annotations

import csv
import random
from decimal import Decimal
from pathlib import Path
from typing import Any

from shank_assistant.corpus.datasets import (
    PRODUCTS,
    Builder,
    Emp,
    Sheet,
    _rng,
    write_csv,
    write_xlsx,
)
from shank_assistant.corpus.facts import fact, inr, round2
from shank_assistant.corpus.markup import Element, Heading, Para, Table
from shank_assistant.corpus.writers import write_pdf

ACCOUNTS = (
    "Northwind Retail Holdings",
    "Bluefin Logistics",
    "Crestview Finance",
    "Harbourline Shipping",
    "Juniper Health Networks",
    "Keystone Insurance Brokers",
    "Larkspur Foods",
    "Meridian Utilities",
    "Oakridge Education Trust",
    "Pinecrest Hotels",
    "Quarry Lane Manufacturing",
    "Riverstone Telecom",
)
STAGES = (("Qualification", 10), ("Proposal", 30), ("Negotiation", 60), ("Closed Won", 100))
REGIONS = {"HYD": "India", "BLR": "India", "PNQ": "India", "SIN": "APAC", "LON": "EMEA"}


# ---- DOC-078 payroll register (restricted, multi-currency) ---------------------------------
PAYROLL_HEADER = (
    "Employee ID",
    "Employee Name",
    "Department",
    "Grade",
    "Office",
    "Pay Currency",
    "Monthly Gross (local)",
    "Planning Rate (INR per unit)",
    "Monthly Gross (INR)",
)


def payroll_rows(facts: dict[str, Any], gen_dir: Path) -> list[tuple[Any, ...]]:
    """November 2026 payroll for the Singapore and London offices (local-currency payroll)."""
    rates = fact(facts, "currency.planning_rates_inr")
    rows: list[tuple[Any, ...]] = []
    with open(gen_dir / "employees.csv", encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            if r["status"] != "active" or r["office"] not in ("SIN", "LON"):
                continue
            cur = r["payroll_currency"]
            rate = Decimal(str(rates[cur]))
            local = round2(Decimal(r["annual_ctc_inr"]) / 12 / rate)
            rows.append(
                (
                    r["employee_id"],
                    r["full_name"],
                    r["department"],
                    r["grade"],
                    r["office"],
                    cur,
                    f"{local:.2f}",
                    f"{rate:.2f}",
                    f"{round2(local * rate):.2f}",
                )
            )
    return sorted(rows)


def payroll_sheets(facts: dict[str, Any], gen_dir: Path) -> list[Sheet]:
    rows = payroll_rows(facts, gen_dir)
    summary: list[tuple[Any, ...]] = []
    for office in ("SIN", "LON"):
        part = [r for r in rows if r[4] == office]
        total_local = sum(Decimal(r[6]) for r in part)
        total_inr = sum(Decimal(r[8]) for r in part)
        summary.append(
            (
                office,
                part[0][5] if part else "",
                len(part),
                f"{total_local:.2f}",
                f"{total_inr:.2f}",
            )
        )
    grand = sum(Decimal(r[8]) for r in rows)
    summary.append(("All", "INR", len(rows), "", f"{grand:.2f}"))
    return [
        Sheet("Payroll Nov 2026", PAYROLL_HEADER, rows),
        Sheet(
            "Summary",
            ("Office", "Pay Currency", "Employees", "Total Gross (local)", "Total Gross (INR)"),
            summary,
        ),
    ]


# ---- DOC-102 / DOC-106 sales pipeline -------------------------------------------------------
PIPELINE_HEADER = (
    "Opportunity ID",
    "Account",
    "Product SKU",
    "Product",
    "Stage",
    "Probability (%)",
    "Amount (INR)",
    "Weighted Amount (INR)",
    "Expected Close",
    "Region",
    "Owner ID",
)


def pipeline_rows(facts: dict[str, Any], emps: list[Emp]) -> list[tuple[Any, ...]]:
    rng = _rng(facts, "DOC-106")  # one seed for both views: same opportunities
    owners = [e for e in emps if e.department == "sales" and e.grade in ("L1", "L2", "L3")]
    rows: list[tuple[Any, ...]] = []
    for i in range(1, 41):
        sku, name, *_rest = PRODUCTS[rng.randrange(len(PRODUCTS))]
        stage, prob = STAGES[rng.randrange(len(STAGES))]
        amount = rng.randrange(8, 160) * 25000
        owner = owners[rng.randrange(len(owners))]
        month = rng.choice(("2026-07", "2026-08", "2026-09"))
        rows.append(
            (
                f"OPP-26Q2-{i:03d}",
                ACCOUNTS[rng.randrange(len(ACCOUNTS))],
                sku,
                name,
                stage,
                prob,
                amount,
                amount * prob // 100,
                f"{month}-{rng.randrange(1, 29):02d}",
                REGIONS[owner.office],
                owner.employee_id,
            )
        )
    return rows


def pipeline_summary(rows: list[tuple[Any, ...]]) -> list[tuple[str, ...]]:
    out: list[tuple[str, ...]] = []
    for stage, prob in STAGES:
        part = [r for r in rows if r[4] == stage]
        out.append(
            (
                stage,
                str(prob),
                str(len(part)),
                inr(sum(r[6] for r in part)),
                inr(sum(r[7] for r in part)),
            )
        )
    out.append(
        ("Total", "", str(len(rows)), inr(sum(r[6] for r in rows)), inr(sum(r[7] for r in rows)))
    )
    return out


SUMMARY_HEADER = ("Stage", "Probability (%)", "Opportunities", "Amount (INR)", "Weighted (INR)")


def _pipeline_xlsx(
    facts: dict[str, Any], emps: list[Emp], doc_id: str, title: str, out: Path
) -> None:
    rows = pipeline_rows(facts, emps)
    write_xlsx(
        [
            Sheet("Opportunities", PIPELINE_HEADER, rows),
            Sheet("Summary", SUMMARY_HEADER, pipeline_summary(rows)),
        ],
        out,
        title,
        doc_id,
    )


def _pipeline_pdf(
    facts: dict[str, Any], emps: list[Emp], doc_id: str, title: str, out: Path
) -> None:
    rows = pipeline_rows(facts, emps)
    top = sorted(rows, key=lambda r: (-r[7], r[0]))[:10]
    regions = sorted({r[9] for r in rows})
    els: list[Element] = [
        Heading(1, "Sales Pipeline Report Q2 FY2026-27"),
        Para(
            "Quarter: July to September 2026 (Q2 of fiscal year FY2026-27). Weighted amount = "
            "amount x stage probability. Row-level data is in the Sales Pipeline Workbook "
            "(DOC-106). Amounts in INR."
        ),
        Heading(2, "Pipeline by stage"),
        Table(SUMMARY_HEADER, tuple(pipeline_summary(rows))),
        Heading(2, "Pipeline by region"),
        Table(
            ("Region", "Opportunities", "Weighted (INR)"),
            tuple(
                (g, str(sum(r[9] == g for r in rows)), inr(sum(r[7] for r in rows if r[9] == g)))
                for g in regions
            ),
        ),
        Heading(2, "Top 10 opportunities by weighted amount"),
        Table(
            (
                "Opportunity ID",
                "Account",
                "Stage",
                "Amount (INR)",
                "Weighted (INR)",
                "Expected Close",
            ),
            tuple((r[0], r[1], r[4], inr(r[6]), inr(r[7]), r[8]) for r in top),
        ),
    ]
    write_pdf(els, out, title, doc_id)


# ---- DOC-043 client SLA performance report ------------------------------------------------
MONTHS = ("Apr 2026", "May 2026", "Jun 2026", "Jul 2026", "Aug 2026", "Sep 2026")


def sla_monthly(facts: dict[str, Any], rng: random.Random) -> list[tuple[str, str, int, int]]:
    """(month label, plan, tickets, responded within target) for H1 FY2026-27 (DOC-043).
    Also the source of the plan totals of the canonical client_sla table (business_data)."""
    out = []
    for m in MONTHS:
        for tier in ("Gold", "Silver", "Bronze"):
            tickets = rng.randrange(60, 220)
            met = tickets - rng.randrange(0, max(2, tickets // 12))
            out.append((m, tier, tickets, met))
    return out


def _sla_pdf(facts: dict[str, Any], emps: list[Emp], doc_id: str, title: str, out: Path) -> None:
    rng = _rng(facts, doc_id)
    sla = fact(facts, "customer_support_sla")
    monthly: list[tuple[str, ...]] = []
    totals: dict[str, list[int]] = {"Gold": [0, 0], "Silver": [0, 0], "Bronze": [0, 0]}
    for m, tier, tickets, met in sla_monthly(facts, rng):
        totals[tier][0] += tickets
        totals[tier][1] += met
        monthly.append((m, tier, str(tickets), str(met), f"{100 * met / tickets:.1f}%"))
    clients = tuple(
        (a, ("Gold", "Silver", "Bronze")[i % 3], f"{rng.randrange(930, 1000) / 10:.1f}%")
        for i, a in enumerate(ACCOUNTS[:8])
    )
    els: list[Element] = [
        Heading(1, "Client SLA Performance Report H1 FY2026-27"),
        Para(
            "Period: 1 April 2026 to 30 September 2026 (first half of FY2026-27). Measures the "
            "share of client tickets that received a first response within the contracted "
            f"target: Gold {sla['gold']['first_response']} ({sla['gold']['availability']}), Silver "
            f"{sla['silver']['first_response']}, Bronze {sla['bronze']['first_response']}."
        ),
        Heading(2, "First-response attainment by month and plan"),
        Table(
            ("Month", "Plan", "Tickets", "Responded within target", "Attainment"), tuple(monthly)
        ),
        Heading(2, "Half-year totals by plan"),
        Table(
            ("Plan", "Tickets", "Responded within target", "Attainment"),
            tuple(
                (t, str(v[0]), str(v[1]), f"{100 * v[1] / v[0]:.1f}%") for t, v in totals.items()
            ),
        ),
        Heading(2, "Attainment by client (top accounts)"),
        Table(("Client", "Plan", "H1 attainment"), clients),
    ]
    write_pdf(els, out, title, doc_id)


# ---- DOC-173 board metrics (restricted) ---------------------------------------------------
BOARD_HEADER = ("Metric", "Unit", "Q1 FY2026-27", "Q2 FY2026-27", "Note")


def board_rows(facts: dict[str, Any]) -> list[tuple[Any, ...]]:
    growth = fact(facts, "strategy_fy2026_27.revenue_growth_target_pct")
    return [
        ("Revenue", "INR crore", "96.40", "102.75", f"FY target growth {growth}%"),
        ("Operating margin", "%", "14.2", "15.1", "After shared costs"),
        (
            "Headcount (period end)",
            "employees",
            "488",
            str(fact(facts, "company.employees_active")),
            "",
        ),
        ("Voluntary attrition (annualised)", "%", "13.8", "12.9", ""),
        ("Billable utilisation", "%", "78.5", "80.2", "Delivery staff only"),
        ("Days sales outstanding", "days", "61", "57", ""),
        ("Gold-plan SLA attainment", "%", "97.9", "98.3", "See DOC-043"),
        ("Cash and equivalents", "INR crore", "41.30", "44.85", "Period end"),
    ]


def _board_csv(facts: dict[str, Any], emps: list[Emp], doc_id: str, title: str, out: Path) -> None:
    write_csv(BOARD_HEADER, board_rows(facts), out)


def _payroll_builder(gen_dir: Path) -> Builder:
    def build(facts: dict[str, Any], emps: list[Emp], doc_id: str, title: str, out: Path) -> None:
        write_xlsx(payroll_sheets(facts, gen_dir), out, title, doc_id)

    return build


def p2_datasets(gen_dir: Path) -> dict[str, Builder]:
    return {
        "payroll_register_xlsx": _payroll_builder(gen_dir),
        "sales_pipeline_xlsx": _pipeline_xlsx,
        "sales_pipeline_pdf": _pipeline_pdf,
        "client_sla_report_pdf": _sla_pdf,
        "board_metrics_csv": _board_csv,
    }
