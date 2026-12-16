"""Phase 5 generated documents: distinct business VIEWS of the canonical structured tables.

Every number comes from `structured.business_data.build_tables` (the same tables the SQL route
queries), so a document answer and a SQL answer about the same records always agree. Each
document is a different slice, period or aggregation (no copies of another document), and the
format (csv/xlsx/pdf/pptx/scan/text) follows data/corpus_plan.csv.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from shank_assistant.corpus.datasets import (
    PRODUCTS,
    Emp,
    Sheet,
    project_status,
    write_csv,
    write_xlsx,
)
from shank_assistant.corpus.datasets_p2 import board_rows
from shank_assistant.corpus.datasets_p3 import seat_sheets, vendor_rows
from shank_assistant.corpus.facts import inr
from shank_assistant.corpus.markup import Bullets, Element, Heading, Para, Table, plain_lines
from shank_assistant.corpus.writers import write_markdown, write_pdf, write_pptx, write_scan

Builder = Callable[[dict[str, Any], list[Emp], str, str, Path], None]
Rows = list[tuple[Any, ...]]
DEPT_NAMES = {
    "it": "IT & Engineering",
    "operations": "Operations",
    "finance": "Finance",
    "sales": "Sales & Marketing",
    "hr": "Human Resources",
    "legal": "Legal & Compliance",
    "admin": "Administration",
    "executive": "Executive Office",
}
MONTH_LABEL = {
    f"2026-{m:02d}": n
    for m, n in zip(
        range(4, 13), ["Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], strict=True
    )
}


class _Tables:
    """Lazily built canonical tables (built once per corpus build)."""

    def __init__(self, gen_dir: Path) -> None:
        self.gen_dir = gen_dir
        self._t: dict[str, Any] | None = None

    def rows(self, name: str) -> Rows:
        if self._t is None:
            from shank_assistant.structured.business_data import build_tables

            self._t = build_tables(self.gen_dir)
        return list(self._t[name].rows)

    def cols(self, name: str) -> tuple[str, ...]:
        self.rows(name)
        assert self._t is not None
        return tuple(c for c, _ in self._t[name].columns)


def _pct(a: float, b: float) -> str:
    return f"{100 * a / b:.1f}%" if b else "n/a"


def _s(rows: Iterable[tuple[Any, ...]]) -> tuple[tuple[str, ...], ...]:
    return tuple(tuple("" if v is None else str(v) for v in r) for r in rows)


def _emit(els: list[Element], fmt: str, out: Path, title: str, doc_id: str, seed: int = 0) -> None:
    if fmt == "pdf":
        write_pdf(els, out, title, doc_id)
    elif fmt == "pptx":
        write_pptx(els, out, title, doc_id)
    elif fmt == "scan":
        write_scan(els, out, doc_id, seed + int(doc_id[4:]))
    elif fmt == "text":
        write_markdown(_markdown(els), out, doc_id)
    else:  # pragma: no cover - plan formats are fixed
        raise ValueError(fmt)


def _markdown(els: list[Element]) -> str:
    out: list[str] = []
    for el in els:
        if isinstance(el, Heading):
            out += ["#" * el.level + " " + el.text, ""]
        elif isinstance(el, Para):
            out += [el.text, ""]
        elif isinstance(el, Bullets):
            out += [f"- {i}" for i in el.items] + [""]
        else:
            out.append("| " + " | ".join(el.header) + " |")
            out.append("|" + "---|" * len(el.header))
            out += ["| " + " | ".join(r) + " |" for r in el.rows]
            out.append("")
    return "\n".join(out)


def text_of(els: list[Element]) -> str:
    return "\n".join(plain_lines(els))


# ---- IT ------------------------------------------------------------------------------------
def _assets_privileged(t: _Tables) -> tuple[tuple[str, ...], Rows]:
    d = {r[0]: r for r in t.rows("directory")}
    rows = [
        (a[0], a[1], a[2], a[3], a[4], d[a[4]][1], d[a[4]][3], d[a[4]][4], a[6], a[7])
        for a in t.rows("it_assets")
        if a[4] in d and d[a[4]][3] in ("L4", "L5")
    ]
    head = (
        "Asset Tag",
        "Type",
        "Model",
        "Office",
        "Employee ID",
        "Assigned To",
        "Grade",
        "Title",
        "Purchase Date",
        "Cost (INR)",
    )
    return head, rows


def _tickets_access(t: _Tables) -> tuple[tuple[str, ...], Rows]:
    """Access-request tickets joined with the requester's name and grade (restricted)."""
    d = {r[0]: r for r in t.rows("directory")}
    head = (*t.cols("it_tickets"), "requester_name", "requester_grade")
    return head, [
        (*r, d[r[6]][1], d[r[6]][3])
        for r in t.rows("it_tickets")
        if r[4] == "Access request" and r[6] in d
    ]


def _shared_devices(t: _Tables) -> tuple[tuple[str, ...], Rows]:
    """Peripheral and mobile devices without assignee or cost (safe for all employees)."""
    rows = [
        (a[0], a[1], a[2], a[3], a[6], a[8], a[9]) for a in t.rows("it_assets") if a[1] != "Laptop"
    ]
    return (
        "Asset Tag",
        "Type",
        "Model",
        "Office",
        "Purchase Date",
        "Refresh Due",
        "Lifecycle Status",
    ), rows


def _tickets_q2_full(t: _Tables) -> tuple[tuple[str, ...], Rows]:
    return t.cols("it_tickets"), [r for r in t.rows("it_tickets") if r[2] == "Q2"]


def _asset_lifecycle(t: _Tables) -> tuple[tuple[str, ...], Rows]:
    c: Counter[tuple[str, str, str, str]] = Counter(
        (a[1], a[2], a[3], a[9]) for a in t.rows("it_assets")
    )
    return ("Type", "Model", "Office", "Lifecycle Status", "Count"), [
        (*k, n) for k, n in sorted(c.items())
    ]


def _sla_monthly(t: _Tables) -> tuple[tuple[str, ...], Rows]:
    agg: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    for r in t.rows("it_tickets"):
        k = (r[1][:7], r[3])
        agg[k][0] += 1
        agg[k][1] += r[12] == "yes"
    return ("Month", "Priority", "Tickets", "Within SLA", "Attainment"), [
        (MONTH_LABEL.get(m, m) + " " + m[:4], p, n, ok, _pct(ok, n))
        for (m, p), (n, ok) in sorted(agg.items())
    ]


def _disposals(t: _Tables) -> tuple[tuple[str, ...], Rows]:
    """Write-off candidates: assets past their refresh date, with purchase cost."""
    rows = [
        (a[0], a[1], a[2], a[3], a[5], a[6], a[7], a[9])
        for a in t.rows("it_assets")
        if a[9] == "Refresh due"
    ]
    return (
        "Asset Tag",
        "Type",
        "Model",
        "Office",
        "Department",
        "Purchase Date",
        "Cost (INR)",
        "Lifecycle Status",
    ), rows


def _desk_dashboard(t: _Tables) -> list[Sheet]:
    agg: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    for r in t.rows("it_tickets"):
        agg[(r[4], r[5])][0] += 1
        agg[(r[4], r[5])][1] += r[9] in ("Resolved", "Closed")
    by_q: Counter[tuple[str, str]] = Counter((r[2], r[3]) for r in t.rows("it_tickets"))
    return [
        Sheet(
            "Category x Office",
            ("Category", "Office", "Tickets", "Resolved or Closed"),
            [(*k, *v) for k, v in sorted(agg.items())],
        ),
        Sheet(
            "Volume by Quarter",
            ("Fiscal Quarter", "Priority", "Tickets"),
            [(*k, n) for k, n in sorted(by_q.items())],
        ),
    ]


def _refresh_due(t: _Tables) -> list[Sheet]:
    rows = [
        (a[0], a[2], a[3], a[5], a[6], a[8], a[9])
        for a in t.rows("it_assets")
        if a[1] == "Laptop" and a[8] <= "2027-03-31"
    ]
    by_office = Counter(r[2] for r in rows)
    return [
        Sheet(
            "Due by 31 Mar 2027",
            (
                "Asset Tag",
                "Model",
                "Office",
                "Department",
                "Purchase Date",
                "Refresh Due",
                "Status",
            ),
            rows,
        ),
        Sheet("Summary", ("Office", "Laptops due"), sorted(by_office.items())),
    ]


def _category_trend(t: _Tables) -> list[Sheet]:
    c: Counter[tuple[str, str]] = Counter((r[1][:7], r[4]) for r in t.rows("it_tickets"))
    cats = sorted({k[1] for k in c})
    months = sorted({k[0] for k in c})
    rows = [(MONTH_LABEL.get(m, m), *(c[(m, cat)] for cat in cats)) for m in months]
    return [Sheet("Tickets by Category", ("Month", *cats), rows)]


def _major_incidents(t: _Tables) -> list[Sheet]:
    rows = [r for r in t.rows("it_tickets") if r[3] in ("P1", "P2")]
    head = t.cols("it_tickets")
    miss = [r for r in rows if r[12] != "yes"]
    return [Sheet("P1-P2 Incidents", head, rows), Sheet("SLA Breaches", head, miss)]


# ---- Operations -----------------------------------------------------------------------------
def _client_sla_rows(t: _Tables) -> tuple[tuple[str, ...], Rows]:
    return (
        "Client",
        "Project ID",
        "Support Plan",
        "Month",
        "Tickets",
        "Responded Within Target",
        "Attainment (%)",
        "Service Credit Due",
    ), t.rows("client_sla")


def _client_quarterly(t: _Tables) -> Rows:
    agg: dict[tuple[str, str, str], list[int]] = defaultdict(lambda: [0, 0])
    for r in t.rows("client_sla"):
        q = "Q1" if r[3] <= "2026-06" else ("Q2" if r[3] <= "2026-09" else "Q3")
        agg[(r[0], r[2], q)][0] += r[4]
        agg[(r[0], r[2], q)][1] += r[5]
    return [(c, p, q, n, ok, _pct(ok, n)) for (c, p, q), (n, ok) in sorted(agg.items())]


def _project_rows(facts: dict[str, Any], emps: list[Emp]) -> tuple[tuple[str, ...], Rows]:
    sheet = project_status(facts, emps, "DOC-050")[0]
    return sheet.header, sheet.rows


# ---- Finance --------------------------------------------------------------------------------
def _budget_vs_actual(t: _Tables) -> tuple[tuple[str, ...], Rows]:
    rows = [
        (
            DEPT_NAMES[r[0]],
            r[1],
            r[2],
            r[3],
            r[4],
            "" if r[5] is None else r[5],
            "" if r[5] is None else _pct(r[5], r[4]),
        )
        for r in t.rows("budgets")
    ]
    return (
        "Department",
        "Fiscal Year",
        "Quarter",
        "Budget Line",
        "Budget (INR)",
        "Actual (INR)",
        "Utilisation",
    ), rows


def _invoice_register(t: _Tables) -> tuple[tuple[str, ...], Rows]:
    return ("Invoice ID", "Project ID", "Client", "Issue Date", "Due Date", "Status"), [
        (r[0], r[1], r[2], r[3], r[4], r[6]) for r in t.rows("invoices")
    ]


def _ar_ageing(t: _Tables) -> list[Sheet]:
    as_of = "2026-12-01"
    from datetime import date

    rows = []
    for r in t.rows("invoices"):
        if r[6] == "Paid":
            continue
        days = (date.fromisoformat(as_of) - date.fromisoformat(r[4])).days
        bucket = (
            "Not due"
            if days <= 0
            else ("1-30" if days <= 30 else ("31-60" if days <= 60 else "60+"))
        )
        rows.append((r[0], r[2], r[4], r[5], max(days, 0), bucket, r[6]))
    totals = Counter[str]()
    for r in rows:
        totals[r[5]] += r[3]
    return [
        Sheet(
            "Open Invoices",
            (
                "Invoice ID",
                "Client",
                "Due Date",
                "Amount (INR)",
                "Days Past Due",
                "Ageing Bucket",
                "Status",
            ),
            rows,
        ),
        Sheet(
            "Ageing Summary (as of 2026-12-01)", ("Bucket", "Amount (INR)"), sorted(totals.items())
        ),
    ]


def _expense_by_category(t: _Tables) -> tuple[tuple[str, ...], Rows]:
    agg: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    for r in t.rows("expense_claims"):
        agg[(r[8], r[5])][0] += 1
        agg[(r[8], r[5])][1] += r[9]
    return ("Fiscal Quarter", "Category", "Claims", "Amount Claimed (INR)"), [
        (*k, *v) for k, v in sorted(agg.items())
    ]


def _payroll_dept_month(t: _Tables) -> list[Sheet]:
    agg: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0, 0.0])
    for r in t.rows("payroll"):
        agg[(r[1], r[4])][0] += 1
        agg[(r[1], r[4])][1] += r[7]
    return [
        Sheet(
            "Payroll Cost by Department",
            ("Department", "Pay Month", "Headcount Paid", "Gross Cost (INR)"),
            [(DEPT_NAMES[d], m, int(n), round(v)) for (d, m), (n, v) in sorted(agg.items())],
        )
    ]


def _exceptions(t: _Tables) -> list[Sheet]:
    """Aggregates only (the claim rows themselves are in the ledger, DOC-072)."""
    agg: dict[tuple[str, str, str], list[int]] = defaultdict(lambda: [0, 0, 0])
    for r in t.rows("expense_claims"):
        if r[13]:
            k = (r[2], r[8], r[13])
            agg[k][0] += 1
            agg[k][1] += r[9]
            agg[k][2] += r[11] == "Rejected"
    return [
        Sheet(
            "Exceptions by Dept-Quarter",
            (
                "Department",
                "Fiscal Quarter",
                "Exception Code",
                "Claims",
                "Amount (INR)",
                "Rejected",
            ),
            [(DEPT_NAMES[d], q, c, *v) for (d, q, c), v in sorted(agg.items())],
        )
    ]


# ---- HR -------------------------------------------------------------------------------------
def _headcount(t: _Tables) -> list[Sheet]:
    d = t.rows("directory")
    c = Counter((r[7], r[2], r[3]) for r in d)
    by_office = Counter(r[7] for r in d)
    return [
        Sheet(
            "Headcount by Office-Dept-Grade",
            ("Office", "Department", "Grade", "Employees"),
            [(o, DEPT_NAMES[dep], g, n) for (o, dep, g), n in sorted(c.items())],
        ),
        Sheet("Office Totals", ("Office", "Employees"), sorted(by_office.items())),
    ]


def _org_chart(t: _Tables) -> list[Sheet]:
    d = {r[0]: r for r in t.rows("directory")}
    teams: dict[str, list[tuple[Any, ...]]] = defaultdict(list)
    for r in d.values():
        teams[r[5]].append(r)
    rows = []
    for team, members in sorted(teams.items()):
        lead = min(members, key=lambda r: (-int(r[3][1]), r[0]))
        rows.append((DEPT_NAMES[lead[2]], team, lead[1], lead[4], len(members)))
    leaders = [(DEPT_NAMES[r[2]], r[1], r[4], r[7]) for r in d.values() if r[3] in ("L4", "L5")]
    return [
        Sheet("Teams", ("Department", "Team", "Team Lead", "Lead Title", "Members"), rows),
        Sheet("Leadership", ("Department", "Name", "Title", "Office"), sorted(leaders)),
    ]


# ---- builders ---------------------------------------------------------------------------------
def p5_datasets(gen_dir: Path) -> dict[str, Builder]:
    t = _Tables(gen_dir)

    def csv_of(fn: Callable[[_Tables], tuple[tuple[str, ...], Rows]]) -> Builder:
        def b(facts: dict[str, Any], emps: list[Emp], doc_id: str, title: str, out: Path) -> None:
            head, rows = fn(t)
            write_csv(head, rows, out)

        return b

    def xlsx_of(fn: Callable[[_Tables], list[Sheet]]) -> Builder:
        def b(facts: dict[str, Any], emps: list[Emp], doc_id: str, title: str, out: Path) -> None:
            write_xlsx(fn(t), out, title, doc_id)

        return b

    def doc_of(fmt: str, fn: Callable[[dict[str, Any], list[Emp]], list[Element]]) -> Builder:
        def b(facts: dict[str, Any], emps: list[Emp], doc_id: str, title: str, out: Path) -> None:
            _emit(fn(facts, emps), fmt, out, title, doc_id, int(facts["meta"]["seed"]))

        return b

    # -- documents built from elements --
    def client_review(_f: dict[str, Any], _e: list[Emp]) -> list[Element]:
        q = _client_quarterly(t)
        return [
            Heading(1, "Quarterly Client Service Review FY2026-27"),
            Heading(2, "Scope"),
            Para(
                "First-response attainment per client and quarter (Q1 April-June, Q2 "
                "July-September, Q3 October-November to date). Source: client SLA register."
            ),
            Heading(2, "Attainment by client and quarter"),
            Table(("Client", "Plan", "Quarter", "Tickets", "Within target", "Attainment"), _s(q)),
            Heading(2, "Service credits"),
            Para(
                "A service credit is due for any month in which first-response attainment is "
                "below 95% (see the Client SLA Policy)."
            ),
        ]

    def project_portfolio(
        facts: dict[str, Any], emps: list[Emp], confidential: bool
    ) -> list[Element]:
        head, rows = _project_rows(facts, emps)
        keep = [
            i
            for i, h in enumerate(head)
            if confidential or ("INR" not in h and "Budget" not in h and "Cost" not in h)
        ]
        rag = Counter(str(r[head.index("RAG Status")]) for r in rows)
        return [
            Heading(1, "Delivery Portfolio Status" + (" and Financials" if confidential else "")),
            Heading(2, "Portfolio summary"),
            Para(
                f"{len(rows)} active client projects. RAG status: "
                + ", ".join(f"{k} {v}" for k, v in sorted(rag.items()))
                + "."
            ),
            Heading(2, "Project list"),
            Table(tuple(head[i] for i in keep), _s(tuple(r[i] for i in keep) for r in rows)),
        ]

    def steering(facts: dict[str, Any], emps: list[Emp]) -> list[Element]:
        head, rows = _project_rows(facts, emps)
        ix = {h: i for i, h in enumerate(head)}
        at_risk = [r for r in rows if r[ix["RAG Status"]] in ("Red", "Amber")]
        team: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
        for r in rows:
            team[r[ix["Delivery Team"]]][0] += 1
            team[r[ix["Delivery Team"]]][1] += r[ix["Budget Hours"]]
            team[r[ix["Delivery Team"]]][2] += r[ix["Hours Used"]]
        return [
            Heading(1, "Delivery Steering Deck: At-risk Projects and Hours Burn"),
            Heading(2, "Projects rated Red or Amber"),
            Table(
                ("Project ID", "Client", "RAG", "Complete %", "Hours burn %"),
                _s(
                    (
                        r[ix["Project ID"]],
                        r[ix["Client"]],
                        r[ix["RAG Status"]],
                        r[ix["Percent Complete"]],
                        _pct(r[ix["Hours Used"]], r[ix["Budget Hours"]]),
                    )
                    for r in at_risk
                ),
            ),
            Heading(2, "Hours by delivery team"),
            Table(
                ("Delivery team", "Projects", "Budget hours", "Hours used", "Burn %"),
                _s((k, v[0], v[1], v[2], _pct(v[2], v[1])) for k, v in sorted(team.items())),
            ),
            Heading(2, "Decision requested"),
            Para(
                "Approve a recovery plan for every Red project whose hours burn exceeds its "
                "percent complete by more than 20 points."
            ),
        ]

    def sla_scan(_f: dict[str, Any], _e: list[Emp]) -> list[Element]:
        agg: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0, 0])
        for r in t.rows("client_sla"):
            if r[3] >= "2026-10":
                k = (r[3], r[2])
                agg[k][0] += r[4]
                agg[k][1] += r[5]
                agg[k][2] += r[7] == "yes"
        return [
            Heading(1, "Q3-to-date Client SLA Attainment by Plan (signed copy)"),
            Para(
                "Signed by the Head of Delivery on 2 December 2026. Totals across all clients on "
                "each plan for October and November 2026."
            ),
            Table(
                ("Month", "Plan", "Tickets", "Within target", "Attainment", "Clients with credit"),
                _s((m, p, v[0], v[1], _pct(v[1], v[0]), v[2]) for (m, p), v in sorted(agg.items())),
            ),
        ]

    def project_scan(facts: dict[str, Any], emps: list[Emp]) -> list[Element]:
        head, rows = _project_rows(facts, emps)
        ix = {h: i for i, h in enumerate(head)}
        team: dict[str, Counter[str]] = defaultdict(Counter)
        for r in rows:
            team[r[ix["Delivery Team"]]][r[ix["RAG Status"]]] += 1
        return [
            Heading(1, "RAG Summary by Delivery Team (scanned steering copy)"),
            Para(
                "Signed summary for the delivery steering meeting. Project-level status is "
                "maintained in the Project Status Workbook."
            ),
            Table(
                ("Delivery team", "Green", "Amber", "Red", "Projects"),
                _s(
                    (k, c["Green"], c["Amber"], c["Red"], sum(c.values()))
                    for k, c in sorted(team.items())
                ),
            ),
        ]

    def service_credits(_f: dict[str, Any], _e: list[Emp]) -> list[Element]:
        due = [r for r in t.rows("client_sla") if r[7] == "yes"]
        by_client = Counter(r[0] for r in due)
        return [
            Heading(1, "Service Credit Working Notes FY2026-27"),
            Para(
                "Operations working notes used to prepare service-credit memos. Rule: a credit "
                "is due for each month in which first-response attainment is below 95%."
            ),
            Heading(2, "Months with a credit due"),
            Table(
                ("Client", "Month", "Plan", "Attainment %"),
                _s((r[0], r[3], r[2], r[6]) for r in due),
            ),
            Heading(2, "Credit months per client"),
            Table(("Client", "Months with credit"), _s(sorted(by_client.items()))),
        ]

    def budget_deck(_f: dict[str, Any], _e: list[Emp]) -> list[Element]:
        agg: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for r in t.rows("budgets"):
            if r[5] is not None:
                agg[r[0]][0] += r[4]
                agg[r[0]][1] += r[5]
        rows = [(DEPT_NAMES[d], inr(b), inr(a), _pct(a, b)) for d, (b, a) in sorted(agg.items())]
        return [
            Heading(1, "Board Budget Review H1 FY2026-27"),
            Heading(2, "Budget versus actual (Q1-Q2, INR)"),
            Table(("Department", "Budget", "Actual", "Utilisation"), tuple(rows)),
            Heading(2, "Notes"),
            Bullets(
                (
                    "Q3 and Q4 actuals are not yet closed.",
                    "Claim-backed lines equal the sum of approved expense claims.",
                )
            ),
        ]

    def expense_stats(_f: dict[str, Any], _e: list[Emp]) -> list[Element]:
        claims = t.rows("expense_claims")
        status = Counter(r[11] for r in claims)
        cat = Counter(r[5] for r in claims)
        return [
            Heading(1, "Expense Claim Statistics FY2026-27 (to date)"),
            Para(f"{len(claims)} claims submitted between April and November 2026."),
            Heading(2, "Claims by status"),
            Table(("Status", "Claims"), _s(sorted(status.items()))),
            Heading(2, "Claims by category"),
            Table(("Category", "Claims"), _s(sorted(cat.items()))),
        ]

    def catalogue(_f: dict[str, Any], _e: list[Emp]) -> list[Element]:
        return [
            Heading(1, "SHANK CORP Product Catalogue FY2026-27"),
            Para(
                "Product descriptions and licence models for customer conversations. List "
                "prices are in the Price Book; discounts beyond the price book need approval "
                "under the Discount Approval Matrix."
            ),
            Table(
                ("SKU", "Product", "Category", "Licence model"),
                _s((p[0], p[1], p[2], p[3]) for p in PRODUCTS),
            ),
        ]

    def pipeline_weekly(_f: dict[str, Any], _e: list[Emp]) -> list[Element]:
        rows = t.rows("sales_pipeline")
        st: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
        for r in rows:
            st[r[4]][0] += 1
            st[r[4]][1] += r[6]
            st[r[4]][2] += r[7]
        return [
            Heading(1, "Weekly Pipeline Report - week ending 27 November 2026"),
            Heading(2, "Pipeline by stage"),
            Table(
                ("Stage", "Opportunities", "Amount (INR)", "Weighted (INR)"),
                _s((k, v[0], inr(v[1]), inr(v[2])) for k, v in sorted(st.items())),
            ),
            Heading(2, "Largest open opportunities"),
            Table(
                ("Opportunity", "Account", "Stage", "Amount (INR)", "Expected close"),
                _s(
                    (r[0], r[1], r[4], inr(r[6]), r[8])
                    for r in sorted(rows, key=lambda r: -r[6])[:10]
                ),
            ),
        ]

    def succession(_f: dict[str, Any], _e: list[Emp]) -> list[Element]:
        d = t.rows("directory")
        leaders = sorted((r for r in d if r[3] == "L5"), key=lambda r: r[2])
        rows = []
        for r in leaders:
            cands = sorted((c for c in d if c[2] == r[2] and c[3] == "L4"), key=lambda c: c[8])
            rows.append(
                (
                    DEPT_NAMES[r[2]],
                    r[4],
                    r[1],
                    cands[0][1] if cands else "external search",
                    "Ready in 1-2 years" if cands else "No internal successor",
                )
            )
        return [
            Heading(1, "Leadership Succession Slate FY2026-27 (restricted)"),
            Para("Prepared by HR for the CEO. Successor = longest-serving L4 in the department."),
            Table(("Department", "Role", "Incumbent", "Successor", "Readiness"), _s(rows)),
        ]

    def leave_util(_f: dict[str, Any], _e: list[Emp]) -> list[Element]:
        recs = t.rows("leave_records")
        c: dict[tuple[str, str], int] = defaultdict(int)
        for r in recs:
            if r[8] == "Approved":
                c[(r[3], r[4])] += r[7]
        return [
            Heading(1, "Leave Utilisation Report H1 FY2026-27"),
            Para("Approved leave days by department and leave type from the leave register."),
            Table(
                ("Department", "Leave type", "Approved days"),
                _s((DEPT_NAMES[d], lt, n) for (d, lt), n in sorted(c.items())),
            ),
        ]

    def vendor_text(facts: dict[str, Any], _e: list[Emp]) -> list[Element]:
        rows = vendor_rows(facts)
        tier = Counter(r[7] for r in rows)
        return [
            Heading(1, "Vendor Register Summary FY2026-27"),
            Para(
                f"{len(rows)} active vendors. Risk tiers: "
                + ", ".join(f"{k} {v}" for k, v in sorted(tier.items()))
                + "."
            ),
            Table(
                ("Vendor ID", "Vendor", "Category", "Contract end", "DPA signed", "Risk tier"),
                _s((r[0], r[1], r[2], r[4], r[6], r[7]) for r in rows),
            ),
        ]

    def facilities_deck(facts: dict[str, Any], emps: list[Emp]) -> list[Element]:
        sh = seat_sheets(facts, emps, "DOC-165")[0]
        latest = [r for r in sh.rows if r[1] == "Sep 2026"]
        return [
            Heading(1, "Facilities Quarterly Update Q2 FY2026-27"),
            Heading(2, "Seat occupancy (September 2026)"),
            Table(
                ("Office", "Employees", "Seats", "Average occupancy %", "Peak %"),
                _s((r[0], r[2], r[3], r[4], r[5]) for r in latest),
            ),
            Heading(2, "Actions"),
            Bullets(
                (
                    "Hot-desking pilot continues where average occupancy is below 60%.",
                    "Evacuation drills twice a year per office.",
                )
            ),
        ]

    def board_scan(facts: dict[str, Any], _e: list[Emp]) -> list[Element]:
        k = {r[0]: r for r in board_rows(facts)}
        rev, margin = k["Revenue"], k["Operating margin"]
        return [
            Heading(1, "Board Meeting Minutes Extract - 20 October 2026 (restricted)"),
            Heading(2, "Item 3: Q2 performance"),
            Para(
                f"The CFO presented the Q2 KPI pack. Revenue was INR {rev[3]} crore against "
                f"INR {rev[2]} crore in Q1; operating margin improved from {margin[2]}% to "
                f"{margin[3]}%. The board noted the reduction in days sales outstanding."
            ),
            Heading(2, "Resolutions"),
            Bullets(
                (
                    "Resolved: the FY2026-27 revenue growth target is unchanged.",
                    "Resolved: management to present a Dubai market evaluation in Q4 "
                    "(evaluation only, no commitment).",
                    "Action: CHRO to report attrition actions at the next meeting.",
                )
            ),
        ]

    def meeting_rooms(facts: dict[str, Any], emps: list[Emp]) -> list[Sheet]:
        rooms = []
        for o in facts["offices"]:
            n = sum(e.office == o["id"] for e in emps)
            for i in range(1, max(2, n // 40) + 1):
                cap = (4, 6, 8, 12, 20)[i % 5]
                rooms.append(
                    (
                        o["id"],
                        f"{o['id']}-MR{i:02d}",
                        cap,
                        "Video bar" if cap >= 8 else "Display only",
                        "Bookable",
                    )
                )
        return [Sheet("Meeting Rooms", ("Office", "Room", "Capacity", "AV", "Booking"), rooms)]

    def maintenance(facts: dict[str, Any], _e: list[Emp]) -> list[Sheet]:
        tasks = (
            ("Fire extinguisher inspection", "Quarterly"),
            ("DG set load test", "Monthly"),
            ("HVAC filter replacement", "Quarterly"),
            ("Evacuation drill", "Half-yearly"),
            ("UPS battery check", "Monthly"),
            ("Pest control", "Monthly"),
            ("Water quality test", "Quarterly"),
            ("Lift safety certification", "Annual"),
        )
        rows = [
            (o["id"], task, freq, "Admin facilities lead")
            for o in facts["offices"]
            for task, freq in tasks
        ]
        return [Sheet("Maintenance Schedule", ("Office", "Task", "Frequency", "Owner"), rows)]

    def supplies(facts: dict[str, Any], _e: list[Emp]) -> list[Sheet]:
        items = (
            ("Printer paper A4 (ream)", 260),
            ("Whiteboard marker (box of 10)", 450),
            ("Notebook (pack of 5)", 300),
            ("Visitor badge holder (pack of 50)", 900),
            ("First-aid kit refill", 1800),
            ("Laptop stand", 1400),
            ("USB-C charger (IT issued)", 2500),
            ("Ergonomic chair (standard)", 14500),
        )
        return [
            Sheet(
                "Approved Rate Card",
                ("Item", "Unit price (INR)", "Order via"),
                [(i, p, "Admin service desk") for i, p in items],
            )
        ]

    def payroll_restricted(_t: _Tables) -> tuple[tuple[str, ...], Rows]:
        return t.cols("payroll"), [r for r in t.rows("payroll") if r[4] == "2026-11"]

    def employee_master(_t: _Tables) -> tuple[tuple[str, ...], Rows]:
        return t.cols("directory"), t.rows("directory")

    def pipeline_csv(_t: _Tables) -> tuple[tuple[str, ...], Rows]:
        """Coverage by region, product and stage (opportunity rows are in DOC-102/106)."""
        agg: dict[tuple[str, str, str], list[int]] = defaultdict(lambda: [0, 0, 0])
        for r in t.rows("sales_pipeline"):
            k = (r[9], r[3], r[4])
            agg[k][0] += 1
            agg[k][1] += r[6]
            agg[k][2] += r[7]
        return (
            "Region",
            "Product",
            "Stage",
            "Opportunities",
            "Amount (INR)",
            "Weighted Amount (INR)",
        ), [(*k, *v) for k, v in sorted(agg.items())]

    def claims_ledger(_t: _Tables) -> tuple[tuple[str, ...], Rows]:
        return t.cols("expense_claims"), t.rows("expense_claims")

    def budget_alloc(_t: _Tables) -> list[Sheet]:
        rows = [(DEPT_NAMES[r[0]], r[2], r[3], r[4]) for r in t.rows("budgets")]
        return [
            Sheet(
                "Budget Allocation", ("Department", "Quarter", "Budget Line", "Budget (INR)"), rows
            )
        ]

    def budget_util(_t: _Tables) -> list[Sheet]:
        agg: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
        for r in t.rows("budgets"):
            if r[5] is not None:
                agg[(r[0], r[2])][0] += r[4]
                agg[(r[0], r[2])][1] += r[5]
        return [
            Sheet(
                "Utilisation by Quarter",
                ("Department", "Quarter", "Utilisation"),
                [(DEPT_NAMES[d], q, _pct(a, b)) for (d, q), (b, a) in sorted(agg.items())],
            )
        ]

    def expense_monthly(_t: _Tables) -> list[Sheet]:
        head, rows = _expense_by_category(t)
        return [Sheet("By Quarter and Category", head, rows)]

    def invoice_calendar(_t: _Tables) -> list[Sheet]:
        c: Counter[tuple[str, str]] = Counter((r[2], r[3][:7]) for r in t.rows("invoices"))
        return [
            Sheet(
                "Invoices Issued",
                ("Client", "Issue Month", "Invoices"),
                [(*k, n) for k, n in sorted(c.items())],
            )
        ]

    def client_deck(f: dict[str, Any], e: list[Emp]) -> list[Element]:
        return client_review(f, e)

    return {
        "p5_assets_privileged_csv": csv_of(_assets_privileged),
        "p5_access_tickets_csv": csv_of(_tickets_access),
        "p5_shared_devices_csv": csv_of(_shared_devices),
        "p5_tickets_q2_csv": csv_of(_tickets_q2_full),
        "p5_asset_lifecycle_csv": csv_of(_asset_lifecycle),
        "p5_it_sla_monthly_csv": csv_of(_sla_monthly),
        "p5_asset_disposals_csv": csv_of(_disposals),
        "p5_desk_dashboard_xlsx": xlsx_of(_desk_dashboard),
        "p5_refresh_due_xlsx": xlsx_of(_refresh_due),
        "p5_category_trend_xlsx": xlsx_of(_category_trend),
        "p5_major_incidents_xlsx": xlsx_of(_major_incidents),
        "p5_client_sla_csv": csv_of(_client_sla_rows),
        "p5_portfolio_pdf": doc_of("pdf", lambda f, e: project_portfolio(f, e, False)),
        "p5_client_review_pptx": doc_of("pptx", client_deck),
        "p5_portfolio_fin_pptx": doc_of("pptx", steering),
        "p5_sla_scan": doc_of("scan", sla_scan),
        "p5_project_scan": doc_of("scan", project_scan),
        "p5_service_credits_text": doc_of("text", service_credits),
        "p5_budget_actual_csv": csv_of(_budget_vs_actual),
        "p5_claims_ledger_csv": csv_of(claims_ledger),
        "p5_invoice_register_csv": csv_of(_invoice_register),
        "p5_payroll_nov_csv": csv_of(payroll_restricted),
        "p5_budget_deck_pptx": doc_of("pptx", budget_deck),
        "p5_expense_stats_text": doc_of("text", expense_stats),
        "p5_ar_ageing_xlsx": xlsx_of(_ar_ageing),
        "p5_budget_alloc_xlsx": xlsx_of(budget_alloc),
        "p5_expense_quarterly_xlsx": xlsx_of(expense_monthly),
        "p5_invoice_calendar_xlsx": xlsx_of(invoice_calendar),
        "p5_payroll_dept_xlsx": xlsx_of(_payroll_dept_month),
        "p5_budget_util_xlsx": xlsx_of(budget_util),
        "p5_exceptions_xlsx": xlsx_of(_exceptions),
        "p5_pipeline_csv": csv_of(pipeline_csv),
        "p5_catalogue_pdf": doc_of("pdf", catalogue),
        "p5_pipeline_weekly_pdf": doc_of("pdf", pipeline_weekly),
        "p5_employee_master_csv": csv_of(employee_master),
        "p5_succession_pdf": doc_of("pdf", succession),
        "p5_leave_util_pdf": doc_of("pdf", leave_util),
        "p5_org_chart_xlsx": xlsx_of(_org_chart),
        "p5_headcount_xlsx": xlsx_of(_headcount),
        "p5_vendor_text": doc_of("text", vendor_text),
        "p5_facilities_pptx": doc_of("pptx", facilities_deck),
        "p5_meeting_rooms_xlsx": _sheets(meeting_rooms),
        "p5_maintenance_xlsx": _sheets(maintenance),
        "p5_supplies_xlsx": _sheets(supplies),
        "p5_board_scan": doc_of("scan", board_scan),
    }


def _sheets(fn: Callable[[dict[str, Any], list[Emp]], list[Sheet]]) -> Builder:
    def b(facts: dict[str, Any], emps: list[Emp], doc_id: str, title: str, out: Path) -> None:
        write_xlsx(fn(facts, emps), out, title, doc_id)

    return b
