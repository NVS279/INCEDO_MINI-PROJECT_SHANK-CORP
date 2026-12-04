"""Structured ("python" source) Phase 1 documents: spreadsheets, CSV exports and a PDF report.

All rows are derived deterministically from the seeded employee directory and facts.yaml
(seed = facts.meta.seed + document number), so foreign keys (employee IDs, managers, teams)
always resolve and totals can be re-computed by validators and evaluation.
"""

from __future__ import annotations

import csv
import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from shank_assistant.corpus.facts import fact, inr, round2, version
from shank_assistant.corpus.markup import Element, Heading, Para, Table
from shank_assistant.corpus.writers import BANNER, FIXED_DT, normalize_zip, write_pdf


@dataclass(frozen=True)
class Emp:
    employee_id: str
    full_name: str
    department: str
    grade: str
    team_id: str
    manager_id: str
    office: str


def load_employees(path: Path) -> list[Emp]:
    with open(path, encoding="utf-8", newline="") as fh:
        return [
            Emp(
                r["employee_id"],
                r["full_name"],
                r["department"],
                r["grade"],
                r["team_id"],
                r["manager_id"],
                r["office"],
            )
            for r in csv.DictReader(fh)
            if r["status"] == "active"
        ]


@dataclass(frozen=True)
class Sheet:
    name: str
    header: tuple[str, ...]
    rows: list[tuple[Any, ...]]


def write_xlsx(sheets: list[Sheet], path: Path, title: str, doc_id: str) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    wb.properties.title, wb.properties.creator = title, "SHANK CORP (synthetic)"
    wb.properties.created = wb.properties.modified = FIXED_DT
    first = True
    for sh in sheets:
        ws = wb.active if first else wb.create_sheet()
        assert ws is not None
        first = False
        ws.title = sh.name
        ws.append(list(sh.header))
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for row in sh.rows:
            ws.append(list(row))
    notes = wb.create_sheet("About")
    notes.append(["Document", doc_id])
    notes.append(["Title", title])
    notes.append(["Notice", BANNER])
    wb.save(str(path))
    normalize_zip(path)


def write_csv(header: tuple[str, ...], rows: list[tuple[Any, ...]], path: Path) -> None:
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


# ---- product list shared by DOC-101 and DOC-105 (consistency is validated) -----------------
PRODUCTS: tuple[tuple[str, str, str, str, int, int], ...] = (
    # sku, name, category, licence model, list price INR (annual), max discount %
    (
        "SKU-KB-100",
        "ShankDesk Service Management",
        "Service management",
        "Per agent per year",
        42000,
        15,
    ),
    (
        "SKU-KB-110",
        "ShankDesk Asset Add-on",
        "Service management",
        "Per 100 assets per year",
        18000,
        10,
    ),
    ("SKU-HR-200", "PeopleFlow HR Suite", "HR software", "Per employee per year", 2400, 20),
    (
        "SKU-HR-210",
        "PeopleFlow Payroll Connector",
        "HR software",
        "Per company per year",
        150000,
        10,
    ),
    ("SKU-FN-300", "LedgerLine Expense Cloud", "Finance software", "Per user per year", 3600, 15),
    ("SKU-FN-310", "LedgerLine Procurement", "Finance software", "Per user per year", 6000, 15),
    ("SKU-DA-400", "InsightHub Analytics", "Data and analytics", "Per creator per year", 54000, 12),
    ("SKU-DA-410", "InsightHub Viewer", "Data and analytics", "Per viewer per year", 9000, 25),
    (
        "SKU-SV-500",
        "Managed Application Support - Silver",
        "Services",
        "Per application per month",
        120000,
        8,
    ),
    (
        "SKU-SV-510",
        "Managed Application Support - Gold",
        "Services",
        "Per application per month",
        210000,
        8,
    ),
)


def _rng(facts: dict[str, Any], doc_id: str) -> random.Random:
    return random.Random(int(facts["meta"]["seed"]) + int(doc_id.split("-")[1]))


def it_asset_register(facts: dict[str, Any], emps: list[Emp], doc_id: str) -> list[Sheet]:
    rng = _rng(facts, doc_id)
    it = [e for e in emps if e.department == "it"][:48]
    models = {
        "Laptop": ("Northwind ProBook 14", 78000),
        "Monitor": ("Clearview 27Q", 21000),
        "Phone": ("Pixelon A5", 32000),
    }
    rows: list[tuple[Any, ...]] = []
    for i, e in enumerate(it, start=1):
        kind = "Laptop" if i % 4 else rng.choice(["Monitor", "Phone"])
        model, cost = models[kind]
        bought = date(2023, 4, 1) + timedelta(days=rng.randrange(0, 1200))
        enc = "Enabled" if kind == "Laptop" else "Not applicable"
        if i == 17:
            enc = "Pending remediation"  # intentional policy exception (disk encryption required)
        status = "In repair" if i in (9, 33) else "In use"
        rows.append(
            (
                f"AST-{i:04d}",
                kind,
                model,
                e.employee_id,
                e.full_name,
                e.office,
                enc,
                bought.isoformat(),
                cost,
                status,
            )
        )
    by_type: dict[str, list[int]] = {}
    for r in rows:
        by_type.setdefault(r[1], []).append(int(r[8]))
    summary = [(k, len(v), sum(v)) for k, v in sorted(by_type.items())]
    summary.append(("Total", len(rows), sum(int(r[8]) for r in rows)))
    return [
        Sheet(
            "Assets",
            (
                "Asset ID",
                "Asset Type",
                "Model",
                "Assigned To",
                "Assignee Name",
                "Office",
                "Disk Encryption",
                "Purchase Date",
                "Cost (INR)",
                "Status",
            ),
            rows,
        ),
        Sheet("Summary", ("Asset Type", "Count", "Total Cost (INR)"), summary),
    ]


def project_status(facts: dict[str, Any], emps: list[Emp], doc_id: str) -> list[Sheet]:
    rng = _rng(facts, doc_id)
    leads = [e for e in emps if e.department == "operations" and e.grade == "L3"][:12]
    clients = [
        "Aranya Retail",
        "Bluepeak Logistics",
        "Coralline Health",
        "Deccan Mutual",
        "Everfield Foods",
        "Fernhill Energy",
        "Granite Telecom",
        "Harbourline Shipping",
        "Indus Edu Trust",
        "Juniper Motors",
        "Kaveri Textiles",
        "Lotus Hospitality",
    ]
    projects: list[tuple[Any, ...]] = []
    milestones: list[tuple[Any, ...]] = []
    for i, (lead, client) in enumerate(zip(leads, clients, strict=True), start=1):
        start = date(2026, 4, 1) + timedelta(days=rng.randrange(0, 120))
        end = start + timedelta(days=rng.choice([120, 180, 240, 300]))
        budget = rng.choice([1200, 1800, 2400, 3600, 4800])
        pct = rng.choice([20, 35, 50, 65, 80, 95])
        used = int(budget * pct / 100 * rng.uniform(0.85, 1.25))
        status = (
            "Red"
            if used > budget * pct / 100 * 1.15
            else ("Amber" if used > budget * pct / 100 * 1.0 else "Green")
        )
        pid = f"PRJ-{i:03d}"
        projects.append(
            (
                pid,
                f"{client} platform support",
                f"{client} (fictional)",
                lead.team_id,
                lead.employee_id,
                lead.full_name,
                start.isoformat(),
                end.isoformat(),
                status,
                pct,
                budget,
                used,
            )
        )
        milestones.append(
            (
                pid,
                "Go-live",
                (start + (end - start) / 2).isoformat(),
                "Done" if pct >= 50 else "Planned",
            )
        )
    return [
        Sheet(
            "Projects",
            (
                "Project ID",
                "Project Name",
                "Client",
                "Delivery Team",
                "Project Manager ID",
                "Project Manager",
                "Start Date",
                "Planned End",
                "RAG Status",
                "Percent Complete",
                "Budget Hours",
                "Hours Used",
            ),
            projects,
        ),
        Sheet("Milestones", ("Project ID", "Milestone", "Target Date", "Status"), milestones),
    ]


def product_rows() -> tuple[tuple[str, ...], list[tuple[Any, ...]]]:
    header = (
        "SKU",
        "Product",
        "Category",
        "Licence Model",
        "List Price (INR)",
        "Max Discount (%)",
        "Status",
    )
    return header, [(*p, "Active") for p in PRODUCTS]


def price_book(facts: dict[str, Any]) -> list[Sheet]:
    rates = fact(facts, "currency.planning_rates_inr")
    rows = [
        (
            sku,
            name,
            price,
            float(round2(Decimal(price) / Decimal(str(rates["SGD"])))),
            float(round2(Decimal(price) / Decimal(str(rates["GBP"])))),
            float(round2(Decimal(price) / Decimal(str(rates["USD"])))),
        )
        for sku, name, _c, _l, price, _d in PRODUCTS
    ]
    rate_rows = [(cur, rates[cur]) for cur in ("USD", "SGD", "GBP", "EUR")]
    return [
        Sheet(
            "Price Book",
            (
                "SKU",
                "Product",
                "List Price (INR)",
                "List Price (SGD)",
                "List Price (GBP)",
                "List Price (USD)",
            ),
            rows,
        ),
        Sheet("Planning Rates", ("Currency", "INR per unit (FY2026-27 planning)"), rate_rows),
    ]


def leave_rows(facts: dict[str, Any], emps: list[Emp], doc_id: str) -> list[tuple[Any, ...]]:
    rng = random.Random(int(facts["meta"]["seed"]) + 122)  # shared by DOC-122 and DOC-124
    del doc_id
    pool = sorted(
        rng.sample([e for e in emps if e.grade in ("L1", "L2", "L3")], 24),
        key=lambda e: e.employee_id,
    )
    rows: list[tuple[Any, ...]] = []
    n = 0
    for e in pool:
        for _ in range(rng.choice([1, 2, 2, 3])):
            n += 1
            kind = rng.choice(["Earned", "Earned", "Casual", "Sick"])
            start = date(2026, 4, 1) + timedelta(days=rng.randrange(0, 175))
            days = rng.choice([1, 1, 2, 3, 5]) if kind != "Earned" else rng.choice([2, 3, 4, 5])
            end = start + timedelta(days=days - 1)
            status = rng.choice(["Approved", "Approved", "Approved", "Pending"])
            rows.append(
                (
                    f"LV-{n:04d}",
                    e.employee_id,
                    e.full_name,
                    e.department,
                    kind,
                    start.isoformat(),
                    end.isoformat(),
                    days,
                    status,
                    e.manager_id,
                )
            )
    return rows


LEAVE_HEADER = (
    "Leave ID",
    "Employee ID",
    "Employee Name",
    "Department",
    "Leave Type",
    "Start Date",
    "End Date",
    "Days",
    "Status",
    "Approver ID",
)


def leave_summary_elements(facts: dict[str, Any], rows: list[tuple[Any, ...]]) -> list[Element]:
    accrual = float(fact(facts, "leave.earned_accrual_per_month"))
    accrued = accrual * 6  # April-September
    cap = version(facts, "leave.carry_forward_max_days", 3)["value"]
    taken: dict[tuple[str, str, str], int] = {}
    for r in rows:
        key = (str(r[1]), str(r[2]), str(r[3]))
        taken.setdefault(key, 0)
        if r[4] == "Earned" and r[8] == "Approved":
            taken[key] += int(r[7])
    table_rows = tuple(
        (eid, name, dept, f"{accrued:.1f}", str(t), f"{accrued - t:.1f}")
        for (eid, name, dept), t in sorted(taken.items())
    )
    dept_totals: dict[str, int] = {}
    for (_e, _n, dept), t in taken.items():
        dept_totals[dept] = dept_totals.get(dept, 0) + t
    return [
        Heading(1, "Leave Balance Summary H1 FY2026-27"),
        Para(
            "Classification: Restricted - HR leadership only. Period: 1 April 2026 to 30 September "
            f"2026. Earned leave accrues at {accrual} days per month, so each employee accrued "
            f"{accrued:.1f} earned days in the period. Only approved earned leave is deducted. "
            f"The year-end carry-forward cap is {cap} days (Leave Policy POL-HR-LEAVE version 3)."
        ),
        Heading(2, "Employee balances"),
        Table(
            (
                "Employee ID",
                "Employee Name",
                "Department",
                "Earned Accrued (days)",
                "Earned Taken (days)",
                "Earned Balance (days)",
            ),
            table_rows,
        ),
        Heading(2, "Approved earned leave by department"),
        Table(
            ("Department", "Earned days taken"),
            tuple((d, str(v)) for d, v in sorted(dept_totals.items())),
        ),
    ]


Builder = Callable[[dict[str, Any], list[Emp], str, str, Path], None]


def _xlsx(fn: Callable[[dict[str, Any], list[Emp], str], list[Sheet]]) -> Builder:
    def build(facts: dict[str, Any], emps: list[Emp], doc_id: str, title: str, out: Path) -> None:
        write_xlsx(fn(facts, emps, doc_id), out, title, doc_id)

    return build


def _catalog_csv(
    facts: dict[str, Any], emps: list[Emp], doc_id: str, title: str, out: Path
) -> None:
    header, rows = product_rows()
    write_csv(header, rows, out)


def _price_book(facts: dict[str, Any], emps: list[Emp], doc_id: str, title: str, out: Path) -> None:
    write_xlsx(price_book(facts), out, title, doc_id)


def _leave_csv(facts: dict[str, Any], emps: list[Emp], doc_id: str, title: str, out: Path) -> None:
    write_csv(LEAVE_HEADER, leave_rows(facts, emps, doc_id), out)


def _leave_pdf(facts: dict[str, Any], emps: list[Emp], doc_id: str, title: str, out: Path) -> None:
    write_pdf(leave_summary_elements(facts, leave_rows(facts, emps, doc_id)), out, title, doc_id)


DATASETS: dict[str, Builder] = {
    "it_asset_register": _xlsx(it_asset_register),
    "project_status": _xlsx(project_status),
    "product_catalog_csv": _catalog_csv,
    "price_book_xlsx": _price_book,
    "leave_register_csv": _leave_csv,
    "leave_summary_pdf": _leave_pdf,
}

__all__ = ["DATASETS", "PRODUCTS", "inr"]
