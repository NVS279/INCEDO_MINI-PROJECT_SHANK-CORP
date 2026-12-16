"""Phase 3 structured documents (deterministic, seeded): 7 items that complete the P3 batch.

Each builder writes one file from facts.yaml and the seeded employee directory, so values are
reproducible and the validator can recompute them. Cross-document links are deliberate:
  * DOC-042 project financials re-use the projects of DOC-050 (same IDs, different facts) ->
    multi-hop questions ("budget of the project managed by ...");
  * DOC-099 support plans repeat customer_support_sla targets -> consistency with DOC-043/052;
  * DOC-143 leave entitlements put India, Singapore and London rules side by side (trap T04).
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

from shank_assistant.corpus.datasets import (
    Builder,
    Emp,
    Sheet,
    project_status,
    write_csv,
    write_xlsx,
)
from shank_assistant.corpus.facts import fact, version

WFH_KEY = "work_from_home.days_per_week_max"


def _rng(facts: dict[str, Any], doc_id: str) -> random.Random:
    return random.Random(int(facts["meta"]["seed"]) + int(doc_id[4:]) * 7919)


# ---- DOC-038 standard hardware catalogue + refresh schedule (employee-wide) ---------------
HW_HEADER = ("Item Code", "Category", "Eligible", "Standard configuration", "Refresh cycle (years)")


def hardware_sheets(facts: dict[str, Any], emps: list[Emp], doc_id: str) -> list[Sheet]:
    cyc = fact(facts, "hardware_standard.refresh_cycle_years")
    items = [
        ("HW-LT-STD", "Laptop", "Grades L1-L3", "14-inch, 16 GB RAM, 512 GB SSD", cyc["laptop"]),
        ("HW-LT-ENG", "Laptop", "Engineering roles", "16-inch, 32 GB RAM, 1 TB SSD", cyc["laptop"]),
        ("HW-LT-EXE", "Laptop", "Grades L4-L5", "13-inch, 16 GB RAM, 1 TB SSD", cyc["laptop"]),
        (
            "HW-DT-STD",
            "Desktop",
            "Shared desks only",
            "Small form factor, 16 GB RAM",
            cyc["desktop"],
        ),
        (
            "HW-MB-STD",
            "Mobile phone",
            "On-call and sales roles",
            "Mid-range, MDM enrolled",
            cyc["mobile_phone"],
        ),
        ("HW-MN-24", "Monitor", "All employees", "24-inch FHD", cyc["monitor"]),
        ("HW-MN-27", "Monitor", "Engineering roles", "27-inch QHD", cyc["monitor"]),
    ]
    rng = _rng(facts, doc_id)
    offices = [o["id"] for o in facts["offices"]]
    sched = []
    for off in offices:
        n_emp = sum(e.office == off for e in emps)
        q = [rng.randrange(0, max(2, n_emp // 12)) for _ in range(4)]
        sched.append((off, n_emp, *q, sum(q)))
    return [
        Sheet("Standard Models", HW_HEADER, items),
        Sheet(
            "Refresh FY2026-27",
            (
                "Office",
                "Employees",
                "Laptops due Q1",
                "Laptops due Q2",
                "Laptops due Q3",
                "Laptops due Q4",
                "Laptops due FY total",
            ),
            sched,
        ),
        Sheet(
            "Asset Tags",
            ("Rule", "Value"),
            [
                ("Asset tag format", fact(facts, "hardware_standard.asset_tag_format")),
                ("Example", "AST-HYD-0142"),
                ("Register of assigned assets", "IT Asset Register (DOC-037), IT managers only"),
            ],
        ),
    ]


# ---- DOC-042 project financials (operations, confidential) --------------------------------
PROJECT_FIN_HEADER = (
    "Project ID",
    "Client",
    "Contract Value (INR)",
    "Billed to Date (INR)",
    "Cost to Date (INR)",
    "Gross Margin (%)",
    "Invoice Status",
)


def project_financial_rows(facts: dict[str, Any], emps: list[Emp]) -> list[tuple[Any, ...]]:
    projects = project_status(facts, emps, "DOC-050")[0].rows  # same projects as DOC-050
    rng = _rng(facts, "DOC-042")
    rows = []
    for p in projects:
        value = p[10] * rng.choice([2400, 2600, 2800, 3000])  # budget hours x blended rate
        billed = int(value * p[9] / 100)
        cost = int(billed * rng.uniform(0.62, 0.88))
        margin = round(100 * (billed - cost) / billed, 1) if billed else 0.0
        status = rng.choice(["Current", "Current", "Overdue 30+ days", "Current"])
        rows.append((p[0], p[2], value, billed, cost, margin, status))
    return rows


def _project_fin_csv(
    facts: dict[str, Any], emps: list[Emp], doc_id: str, title: str, out: Path
) -> None:
    write_csv(PROJECT_FIN_HEADER, project_financial_rows(facts, emps), out)


# ---- DOC-099 support plans service catalogue (employee-wide) ------------------------------
def _support_csv(
    facts: dict[str, Any], emps: list[Emp], doc_id: str, title: str, out: Path
) -> None:
    sla = fact(facts, "customer_support_sla")
    rows = []
    for p in fact(facts, "support_plans"):
        t = sla[p["plan"].lower()]
        rows.append(
            (
                p["code"],
                p["plan"],
                t["first_response"],
                t["availability"],
                p["included_hours_per_month"],
                p["monthly_fee_inr"],
                "Monthly service review" if p["plan"] != "Bronze" else "Quarterly review",
            )
        )
    write_csv(
        (
            "Plan Code",
            "Plan",
            "First Response Target",
            "Availability",
            "Included Hours per Month",
            "Monthly Fee (INR)",
            "Governance",
        ),
        rows,
        out,
    )


# ---- DOC-128 leave balances register (HR, confidential) -----------------------------------
def leave_balance_sheets(facts: dict[str, Any], emps: list[Emp], doc_id: str) -> list[Sheet]:
    rng = _rng(facts, doc_id)
    lv = fact(facts, "leave")
    cap = version(facts, "leave.carry_forward_max_days", 3)["value"]
    india = sorted(
        rng.sample([e for e in emps if e.office in ("HYD", "BLR", "PNQ")], 30),
        key=lambda e: e.employee_id,
    )
    rows = []
    for e in india:
        carried = rng.randrange(0, cap + 1)
        accrued = lv["earned_accrual_per_month"] * 8  # April-November 2026
        el_used = rng.randrange(0, 10)
        rows.append(
            (
                e.employee_id,
                e.department,
                e.office,
                carried,
                accrued,
                el_used,
                carried + accrued - el_used,
                rng.randrange(0, lv["casual_days_per_year"] + 1),
                rng.randrange(0, 6),
            )
        )
    return [
        Sheet(
            "Balances 2026-11-30",
            (
                "Employee ID",
                "Department",
                "Office",
                "EL carried forward",
                "EL accrued FY2026-27",
                "EL used",
                "EL balance",
                "CL used",
                "SL used",
            ),
            rows,
        ),
        Sheet(
            "Notes",
            ("Item", "Value"),
            [
                ("EL", "Earned leave; accrues per month (India offices)"),
                ("CL", "Casual leave"),
                ("SL", "Sick leave"),
                ("Carry-forward cap (POL-HR-LEAVE v3)", f"{cap} days"),
            ],
        ),
    ]


# ---- DOC-143 leave entitlements by office (employee-wide) ---------------------------------
def leave_entitlement_sheets(facts: dict[str, Any], emps: list[Emp], doc_id: str) -> list[Sheet]:
    lv, intl = fact(facts, "leave"), fact(facts, "leave_intl")
    cap = version(facts, "leave.carry_forward_max_days", 3)["value"]
    rows: list[tuple[Any, ...]] = [
        (
            o,
            "POL-HR-LEAVE v3",
            lv["earned_days_per_year"],
            lv["casual_days_per_year"],
            lv["sick_days_per_year"],
            cap,
        )
        for o in ("HYD", "BLR", "PNQ")
    ]
    rows.append(
        (
            "SIN",
            "POL-HR-LEAVE-INTL v1",
            intl["SIN"]["annual_days"],
            "-",
            intl["SIN"]["sick_days_outpatient"],
            "local rules",
        )
    )
    rows.append(
        ("LON", "POL-HR-LEAVE-INTL v1", intl["LON"]["annual_days"], "-", "statutory", "local rules")
    )
    return [
        Sheet(
            "Entitlements",
            (
                "Office",
                "Governing policy",
                "Annual / earned leave (days)",
                "Casual leave (days)",
                "Sick leave (days)",
                "Carry-forward cap (days)",
            ),
            rows,
        ),
        Sheet(
            "Other leave (India)",
            ("Leave type", "Entitlement"),
            [
                ("Maternity", f"{lv['maternity_weeks']} weeks"),
                ("Paternity", f"{lv['paternity_days']} days"),
                ("Bereavement", f"{lv['bereavement_days']} days"),
                ("Public holidays", f"{lv['public_holidays_india']} per calendar year"),
            ],
        ),
    ]


# ---- DOC-149 vendor register (legal, confidential) ----------------------------------------
VENDORS = (
    ("Acorn Cloud Hosting", "Cloud infrastructure", "it"),
    ("Banyan Facilities Services", "Facilities management", "admin"),
    ("Cedar Payroll Bureau", "Payroll processing", "hr"),
    ("Delta Travel Desk", "Corporate travel", "finance"),
    ("Elm Security Monitoring", "Managed security", "it"),
    ("Fig Office Supplies", "Office supplies", "admin"),
    ("Ginkgo Recruitment Partners", "Recruitment", "hr"),
    ("Hazel Legal Associates", "External counsel", "legal"),
    ("Iris Analytics Licensing", "Software licences", "it"),
    ("Jacaranda Catering", "Cafeteria", "admin"),
    ("Kapok Courier Network", "Logistics", "operations"),
    ("Laurel Training Academy", "Training", "hr"),
    ("Magnolia Telecom", "Connectivity", "it"),
    ("Neem Insurance Brokers", "Insurance", "finance"),
    ("Olive Print Studio", "Printing", "sales"),
    ("Peepal Data Centre", "Co-location", "operations"),
)


def vendor_rows(facts: dict[str, Any]) -> list[tuple[Any, ...]]:
    rng = _rng(facts, "DOC-149")
    rows = []
    for i, (name, cat, dept) in enumerate(VENDORS, start=1):
        spend = rng.choice([4, 6, 9, 12, 18, 24, 36, 48, 75]) * 100000
        personal = cat in (
            "Payroll processing",
            "Recruitment",
            "Insurance",
            "Corporate travel",
            "Managed security",
            "Cloud infrastructure",
        )
        rows.append(
            (
                f"VEN-{i:04d}",
                f"{name} (fictional)",
                cat,
                dept,
                f"2027-{rng.randrange(1, 13):02d}-{rng.choice([15, 28]):02d}",
                spend,
                "Yes" if personal else "Not required",
                "High" if personal and spend >= 1800000 else ("Medium" if personal else "Low"),
            )
        )
    return rows


def _vendor_csv(facts: dict[str, Any], emps: list[Emp], doc_id: str, title: str, out: Path) -> None:
    write_csv(
        (
            "Vendor ID",
            "Vendor",
            "Category",
            "Owning Department",
            "Contract End",
            "Annual Spend (INR)",
            "DPA Signed",
            "Risk Tier",
        ),
        vendor_rows(facts),
        out,
    )


# ---- DOC-165 seat utilisation (admin, confidential) ---------------------------------------
def seat_sheets(facts: dict[str, Any], emps: list[Emp], doc_id: str) -> list[Sheet]:
    rng = _rng(facts, doc_id)
    rows = []
    for o in facts["offices"]:
        n = sum(e.office == o["id"] for e in emps)
        seats = int(n * 0.7) + 5
        for m in ("Jul 2026", "Aug 2026", "Sep 2026"):
            occ = rng.randrange(48, 86)
            peak = min(100, occ + rng.randrange(8, 20))
            rows.append((o["id"], m, n, seats, occ, peak, rng.choice(["Tue", "Wed", "Thu"])))
    return [
        Sheet(
            "Utilisation Q2 FY2026-27",
            (
                "Office",
                "Month",
                "Employees",
                "Desks",
                "Average occupancy (%)",
                "Peak occupancy (%)",
                "Peak day",
            ),
            rows,
        ),
        Sheet(
            "Context",
            ("Item", "Value"),
            [
                (
                    "WFH limit in force from 2026-07-01",
                    f"{version(facts, WFH_KEY, 2)['value']} days per week",
                ),
                ("Desk ratio planning assumption", "0.7 desks per employee"),
            ],
        ),
    ]


def _xlsx(fn: Any) -> Builder:
    def build(facts: dict[str, Any], emps: list[Emp], doc_id: str, title: str, out: Path) -> None:
        write_xlsx(fn(facts, emps, doc_id), out, title, doc_id)

    return build


def p3_datasets() -> dict[str, Builder]:
    return {
        "hardware_standard_xlsx": _xlsx(hardware_sheets),
        "project_financials_csv": _project_fin_csv,
        "support_plans_csv": _support_csv,
        "leave_balances_xlsx": _xlsx(leave_balance_sheets),
        "leave_entitlements_xlsx": _xlsx(leave_entitlement_sheets),
        "vendor_register_csv": _vendor_csv,
        "seat_utilisation_xlsx": _xlsx(seat_sheets),
    }
