"""Natural language -> parameterized SQL for common business-data questions (spec 02-D).

Spec preference: "parameterized query templates for common questions; flexible NL->SQL via an
approved local model". This module is the template layer: a deterministic slot parser turns a
question into a QuerySpec (dataset, aggregate, measure, filters, grouping, ordering) and the SQL is
BUILT by code with every user-derived value bound as a parameter — no question text is ever
concatenated into SQL. The same validator + sandbox then run it, so the parser is a convenience,
not a security boundary. Questions it cannot map return None; the caller may try the opt-in LLM
path (llm_sql.py) or fall back to document retrieval.

Categorical filter values are matched against the snapshot's actual distinct values (so new
categories need no code change); dataset/measure vocabulary lives in VOCAB below.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from shank_assistant.auth.identity import UserContext

DEPARTMENTS = {
    "it": ("it & engineering", "it and engineering", "engineering", "it department", "it team"),
    "operations": ("operations & services", "operations", "services", "service delivery"),
    "finance": ("finance",),
    "sales": ("sales & marketing", "sales", "marketing"),
    "hr": ("human resources", "hr"),
    "legal": ("legal & compliance", "legal", "compliance"),
    "admin": ("administration", "admin"),
    "executive": ("executive leadership", "executive"),
}
OFFICES = {
    "HYD": ("hyderabad",),
    "BLR": ("bengaluru", "bangalore"),
    "PNQ": ("pune",),
    "SIN": ("singapore",),
    "LON": ("london",),
}
MONTHS = {
    m: i
    for i, m in enumerate(
        (
            "january",
            "february",
            "march",
            "april",
            "may",
            "june",
            "july",
            "august",
            "september",
            "october",
            "november",
            "december",
        ),
        start=1,
    )
}
QUARTER_WORDS = {
    "q1": "Q1",
    "first quarter": "Q1",
    "april to june": "Q1",
    "q2": "Q2",
    "second quarter": "Q2",
    "july to september": "Q2",
    "q3": "Q3",
    "third quarter": "Q3",
    "october to december": "Q3",
    "q4": "Q4",
    "fourth quarter": "Q4",
    "january to march": "Q4",
}


@dataclass(frozen=True)
class DatasetVocab:
    triggers: tuple[str, ...]  # regex fragments that select the dataset
    measures: dict[str, str]  # phrase regex -> SQL expression (first match wins)
    default_measure: str | None
    noun: str
    group_cols: dict[str, str]  # phrase -> column
    quarter_col: str | None
    date_col: str | None  # ISO date column used for month filters
    month_col: str | None  # YYYY-MM column
    id_cols: dict[str, str]  # regex -> column
    match_cols: tuple[str, ...]  # categorical columns matched against distinct values
    list_cols: tuple[str, ...]
    self_col: str | None = None
    team_col: str | None = None


_SLA_PCT = "ROUND(100.0 * SUM(CASE WHEN sla_met = 'yes' THEN 1 ELSE 0 END) / COUNT(sla_met), 1)"
VOCAB: dict[str, DatasetVocab] = {
    "expense_claims": DatasetVocab(
        (r"expense", r"\bclaims?\b", r"reimburse"),
        {r"\bamount|spen[dt]|total|value|how much|worth": "amount_inr"},
        "amount_inr",
        "expense claims",
        {
            "department": "department",
            "office": "office",
            "category": "category",
            "quarter": "fiscal_quarter",
            "status": "status",
            "exception": "exception_code",
            "approver": "approver_level",
            "employee": "employee_id",
        },
        "fiscal_quarter",
        "expense_date",
        None,
        {r"EXP-26-\d{5}": "claim_id", r"SCE-\d{4}": "employee_id", r"TM-[A-Z]+-\w+": "team_id"},
        (
            "department",
            "office",
            "category",
            "status",
            "approver_level",
            "exception_code",
            "fiscal_quarter",
            "receipt_attached",
        ),
        (
            "claim_id",
            "employee_id",
            "category",
            "expense_date",
            "submitted_date",
            "amount_inr",
            "status",
        ),
        self_col="employee_id",
        team_col="team_id",
    ),
    "budgets": DatasetVocab(
        (r"\bbudget", r"overspen", r"over budget", r"under budget", r"variance"),
        {
            r"variance|over budget|overspen|under budget|remaining|headroom": (
                "SUM(actual_inr) - SUM(budget_inr)"
            ),
            r"\bactual|spent|spend": "actual_inr",
        },
        "budget_inr",
        "budget lines",
        {
            "department": "department",
            "quarter": "fiscal_quarter",
            "line": "budget_line",
            "category": "budget_line",
        },
        "fiscal_quarter",
        None,
        None,
        {},
        ("department", "fiscal_quarter", "budget_line"),
        ("department", "fiscal_quarter", "budget_line", "budget_inr", "actual_inr"),
    ),
    "it_tickets": DatasetVocab(
        (r"\btickets?\b", r"\bincidents?\b", r"service desk", r"helpdesk"),
        {
            (
                r"sla (?:attainment|compliance|met)|met (?:the )?sla|within sla|"
                r"percentage|% "
            ): _SLA_PCT,
            r"resolution (?:time|hours)|time to resolve": "resolution_hours",
            r"response (?:time|minutes)": "response_minutes",
        },
        None,
        "tickets",
        {
            "priority": "priority",
            "category": "category",
            "office": "office",
            "quarter": "fiscal_quarter",
            "status": "status",
            "department": "requester_department",
            "assignee": "assignee_id",
        },
        "fiscal_quarter",
        "opened_date",
        None,
        {r"INC-26-\d{5}": "ticket_id", r"SCE-\d{4}": "requester_id"},
        ("priority", "category", "office", "status", "fiscal_quarter", "sla_met"),
        (
            "ticket_id",
            "opened_date",
            "priority",
            "category",
            "status",
            "resolution_hours",
            "sla_met",
        ),
        self_col="requester_id",
    ),
    "it_assets": DatasetVocab(
        (
            r"\bassets?\b",
            r"laptops?",
            r"monitors?",
            r"mobile phones?",
            r"desktops?",
            r"devices?",
            r"hardware (?:items|inventory)",
        ),
        {r"\bcost|value|spend|worth": "cost_inr"},
        None,
        "assets",
        {
            "type": "asset_type",
            "office": "office",
            "department": "department",
            "model": "model",
            "status": "lifecycle_status",
        },
        None,
        "purchase_date",
        None,
        {r"AST-[A-Z]{3}-\d{4}": "asset_tag", r"SCE-\d{4}": "assigned_to"},
        ("asset_type", "office", "department", "lifecycle_status", "model"),
        (
            "asset_tag",
            "asset_type",
            "model",
            "office",
            "purchase_date",
            "refresh_due",
            "lifecycle_status",
        ),
        self_col="assigned_to",
    ),
    "invoices": DatasetVocab(
        (r"\binvoices?\b", r"\bbilled\b", r"receivable"),
        {r"\bamount|value|total|how much|outstanding": "amount_inr"},
        "amount_inr",
        "invoices",
        {"client": "client", "status": "status", "project": "project_id"},
        None,
        "issue_date",
        None,
        {r"INV-26-\d{4}": "invoice_id", r"PRJ-\d{3}": "project_id"},
        ("status", "client"),
        ("invoice_id", "project_id", "client", "issue_date", "due_date", "amount_inr", "status"),
    ),
    "sales_pipeline": DatasetVocab(
        (r"pipeline", r"opportunit", r"\bdeals?\b"),
        {r"weighted": "weighted_amount_inr", r"\bamount|value|total|how much|worth": "amount_inr"},
        "amount_inr",
        "opportunities",
        {
            "stage": "stage",
            "region": "region",
            "product": "product",
            "account": "account",
            "owner": "owner_id",
        },
        None,
        "expected_close",
        None,
        {
            r"OPP-26Q2-\d{3}": "opportunity_id",
            r"SKU-[A-Z]{2}-\d{3}": "product_sku",
            r"SCE-\d{4}": "owner_id",
        },
        ("stage", "region", "product", "account"),
        (
            "opportunity_id",
            "account",
            "product",
            "stage",
            "amount_inr",
            "weighted_amount_inr",
            "expected_close",
        ),
        self_col="owner_id",
    ),
    "leave_records": DatasetVocab(
        (
            r"leave (?:records?|requests?|register|applications?|taken)",
            r"on leave",
            r"days of leave",
            r"leave days",
            r"\bleaves? (?:were|was) (?:taken|approved|recorded)",
        ),
        {r"\bdays\b": "days"},
        None,
        "leave records",
        {
            "type": "leave_type",
            "department": "department",
            "status": "status",
            "employee": "employee_id",
        },
        None,
        "start_date",
        None,
        {r"LV-\d{4}": "leave_id", r"SCE-\d{4}": "employee_id"},
        ("leave_type", "department", "status"),
        ("leave_id", "employee_id", "leave_type", "start_date", "end_date", "days", "status"),
        self_col="employee_id",
    ),
    "client_sla": DatasetVocab(
        (r"attainment", r"service credits?", r"first[- ]response .*client", r"client sla"),
        {
            r"attainment|percentage|%": "attainment_pct",
            r"tickets": "tickets",
        },
        None,
        "client-months",
        {"client": "client", "plan": "support_plan", "month": "month"},
        None,
        None,
        "month",
        {r"PRJ-\d{3}": "project_id"},
        ("client", "support_plan", "service_credit_due"),
        ("client", "support_plan", "month", "tickets", "attainment_pct", "service_credit_due"),
    ),
    "payroll": DatasetVocab(
        (r"\bsalary", r"\bsalaries", r"payroll", r"\bpayslip", r"gross pay", r"\bmy pay\b"),
        {r"gross|salary|salaries|pay|payroll|cost": "gross_inr"},
        "gross_inr",
        "payroll rows",
        {"department": "department", "grade": "grade", "office": "office", "month": "pay_month"},
        None,
        None,
        "pay_month",
        {r"SCE-\d{4}": "employee_id"},
        ("department", "grade", "office", "pay_currency"),
        ("employee_id", "pay_month", "pay_currency", "gross_local", "gross_inr"),
        self_col="employee_id",
    ),
    "directory": DatasetVocab(
        (
            r"how many (?:employees|staff|people|persons)\b",
            r"headcount",
            r"number of (?:employees|staff|people)",
            # Rankings over people counts ("Which office has the most employees?").
            r"(?:most|fewest|least|largest|smallest) (?:number of )?(?:employees|staff|people)",
            r"reports? to",
            r"who (?:is|are) (?:in|on) ",
            r"list (?:the )?employees",
        ),
        {},
        None,
        "employees",
        {
            "department": "department",
            "grade": "grade",
            "office": "office",
            "team": "team_id",
            "title": "title",
        },
        None,
        "join_date",
        None,
        {r"SCE-\d{4}": "employee_id", r"TM-[A-Z]+-\w+": "team_id"},
        ("department", "grade", "office", "title"),
        ("employee_id", "full_name", "department", "grade", "title", "office"),
    ),
}
DATASET_ORDER = (
    "payroll",
    "client_sla",
    "budgets",
    "invoices",
    "sales_pipeline",
    "it_tickets",
    "it_assets",
    "leave_records",
    "expense_claims",
    "directory",
)
# Cues that the user wants computed records, not a policy rule ("how many sick days do I get").
DATA_CUES = re.compile(
    r"\b(how many|number of|count|total|sum|average|avg|mean|highest|lowest|largest|smallest|"
    r"most|least|top \d+|top|list|show|which|what (?:is|was|were|are) the (?:total|average|sum)|"
    r"breakdown|per|"
    r"by (?:department|office|quarter|month|priority|category|stage|region|grade|plan|status)|"
    r"how much|spent|outstanding|overdue|attainment|variance|compare)\b",
    re.I,
)
POLICY_CUES = re.compile(
    r"\b(policy|entitle|allowed|eligible|eligibility|rule|cap|limit per|per year|per month|"
    r"maximum allowed|according to the|handbook|procedure|should i|can i|must i|how do i|"
    r"deadline)\b",
    re.I,
)


@dataclass
class QuerySpec:
    dataset: str
    agg: str  # count | sum | avg | max | min | list
    measure: str | None
    group_by: list[str] = field(default_factory=list)
    filters: list[tuple[str, str, Any]] = field(default_factory=list)  # (sql expr, op, value)
    order_desc: bool | None = None
    limit: int | None = None
    labels: list[str] = field(default_factory=list)  # human-readable filter description


def detect_dataset(question: str, readable: set[str]) -> str | None:
    q = question.lower()
    for ds in DATASET_ORDER:
        if any(re.search(t, q) for t in VOCAB[ds].triggers):
            if ds == "payroll" and "payroll" not in readable and "payroll_summary" in readable:
                return "payroll_summary"
            return ds
    return None


def looks_like_data_question(question: str) -> bool:
    """Data cue present and no policy cue dominates (used by the router)."""
    q = question.lower()
    if not DATA_CUES.search(q):
        return False
    if POLICY_CUES.search(q) and not re.search(
        r"\b(my|our|team|department)\b.*\b(claims?|tickets?|invoices?|assets?|pipeline|budget)", q
    ):
        return False
    return detect_dataset(q, set(VOCAB) | {"payroll_summary"}) is not None


def _word(q: str, phrase: str) -> bool:
    return re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", q) is not None


_STOP = frozenset({"in", "on", "of", "the", "a", "an", "and", "or", "for", "to", "with"})


def _value_in(q: str, value: str) -> bool:
    """A categorical value is mentioned: exact phrase, its plural ("laptops" -> Laptop), or, for
    values with two or more content words, all of them in any order ("due for refresh" ->
    "Refresh due"). Single-content-word values need the phrase itself (avoids loose matches)."""
    v = value.lower()
    if _word(q, v) or _word(q, v + "s") or _word(q, v + "es"):
        return True
    content = [w for w in re.findall(r"[a-z0-9]+", v) if w not in _STOP]
    return len(content) >= 2 and all(_word(q, w) or _word(q, w + "s") for w in content)


# Split a compound question ("How many X ..., and what is the policy on Y?") so that the SQL
# route parses only the clause about records; the other clause is answered from documents.
# P7A: a preposition may lead the second clause ("..., and at what percentage ...", "and in
# which office ..."); without it the document half of a mixed question was dropped.
_CLAUSE_SPLIT = re.compile(
    r",?\s+and\s+(?=(?:(?:at|in|for|from|to|by|under|with|after|before|within)\s+)?"
    r"(?:what|how|who|which|when|where|is|are|does|do|can|on)\b)|;\s*|\?\s+",
    re.I,
)


def data_clause(question: str, readable: set[str] | None = None) -> str:
    """The first clause that names a dataset; the whole question when none or only one clause."""
    parts = [p.strip() for p in _CLAUSE_SPLIT.split(question) if p and p.strip()]
    if len(parts) < 2:
        return question
    names = readable if readable is not None else set(VOCAB) | {"payroll_summary"}
    for part in parts:
        if detect_dataset(part, names) is not None:
            return part
    return question


def parse(
    question: str,
    user: UserContext,
    readable: set[str],
    distinct: dict[str, dict[str, list[str]]],
) -> QuerySpec | None:
    """`distinct`: dataset -> column -> distinct values in the snapshot (for value matching)."""
    q = " " + re.sub(r"\s+", " ", question.lower()).strip() + " "
    ds = detect_dataset(q, readable)
    if ds is None:
        return None
    if ds == "payroll_summary":
        return _parse_payroll_summary(q)
    v = VOCAB[ds]
    spec = QuerySpec(dataset=ds, agg="list", measure=None)

    measure = next((m for pat, m in v.measures.items() if re.search(pat, q)), None)
    if re.search(r"\b(average|avg|mean)\b", q):
        spec.agg, spec.measure = "avg", measure or v.default_measure
    elif re.search(r"\b(how many|number of|count|headcount)\b", q) and not (
        measure and re.search(r"how many (days|hours|minutes|rupees)", q)
    ):
        spec.agg = "count"
        if measure and measure.startswith("ROUND("):
            spec.agg, spec.measure = "raw", measure
    elif measure and measure.startswith(("ROUND(", "SUM(")):
        spec.agg, spec.measure = "raw", measure
    elif re.search(r"\b(total|sum|how much|overall|combined)\b", q) or (
        measure and re.search(r"\b(spent|outstanding|worth|value)\b", q)
    ):
        spec.agg, spec.measure = "sum", measure or v.default_measure
    elif measure and re.search(r"\b(by|per|each|across)\b", q):
        spec.agg, spec.measure = "sum", measure
    m_top = re.search(
        r"\b(top|largest|biggest|highest|most|maximum|max|lowest|smallest|least|fewest|minimum|min|"
        r"oldest|earliest|latest|newest)\b(?: (\d+))?",
        q,
    )

    # grouping: "by X", "per X", "each X", "which X"
    for phrase, col in v.group_cols.items():
        hit = re.search(
            rf"\b(by|per|each|every|across|which|what) (?:\w+ )?{phrase}s?\b", q
        ) or re.search(rf"\b{phrase}[- ]wise\b|\bbreakdown by {phrase}", q)
        if hit and col not in spec.group_by:
            spec.group_by.append(col)
    if (
        spec.group_by
        and spec.agg == "list"
        and measure is None
        and m_top
        and (m_top.group(1) in ("most", "least", "fewest"))
    ):
        # "which office has the most claims": a ranking by NUMBER of records. Ranking by an
        # amount needs a measure phrase ("highest total amount", "spent the most").
        spec.agg = "count"
    if spec.group_by and spec.agg == "list":
        spec.agg = "sum" if (measure or v.default_measure) else "count"
        spec.measure = measure or v.default_measure if spec.agg == "sum" else None
    if m_top:
        word = m_top.group(1)
        spec.order_desc = word not in (
            "lowest",
            "smallest",
            "least",
            "fewest",
            "minimum",
            "min",
            "oldest",
            "earliest",
        )
        n = m_top.group(2)
        spec.limit = (
            int(n)
            if n
            else (1 if not re.search(r"\b(top|largest|biggest)\b", q) or spec.group_by else 5)
        )
        if spec.agg == "list" and not spec.group_by:
            spec.measure = measure or v.default_measure or next(iter(v.measures.values()), None)
            if (
                spec.measure is None
                and word in ("oldest", "earliest", "latest", "newest")
                and v.date_col
            ):
                spec.measure = v.date_col

    _filters(q, question, user, spec, v, distinct.get(ds, {}))
    _dedupe_filters(spec)
    if spec.agg == "list" and not spec.filters and spec.limit is None:
        return None  # "show the tickets" with no constraint: too broad for a citation
    return spec


def _dedupe_filters(spec: QuerySpec) -> None:
    """The same constraint can be matched twice ("L4 staff ... grade L4"); keep one copy."""
    seen: list[tuple[str, str, Any]] = []
    for f in spec.filters:
        if f not in seen:
            seen.append(f)
    spec.filters = seen
    spec.labels = list(dict.fromkeys(spec.labels))


def _parse_payroll_summary(q: str) -> QuerySpec:
    spec = QuerySpec("payroll_summary", "list", None)
    for d, names in DEPARTMENTS.items():
        if any(_word(q, n) for n in names):
            spec.filters.append(("department", "=", d))
            spec.labels.append(f"department = {d}")
            break
    g = re.search(r"\b(l[1-5])\b", q)
    if g:
        spec.filters.append(("grade", "=", g.group(1).upper()))
        spec.labels.append(f"grade = {g.group(1).upper()}")
    return spec


def _filters(
    q: str,
    raw: str,
    user: UserContext,
    spec: QuerySpec,
    v: DatasetVocab,
    distinct: dict[str, list[str]],
) -> None:
    used: set[str] = set()

    def add(expr: str, op: str, value: Any, label: str) -> None:
        spec.filters.append((expr, op, value))
        spec.labels.append(label)
        used.add(expr)

    for pat, col in v.id_cols.items():
        ids = sorted(set(re.findall(pat, raw.upper())))
        if ids and col not in spec.group_by:
            if len(ids) == 1:
                add(col, "=", ids[0], f"{col} = {ids[0]}")
            else:
                add(col, "IN", tuple(ids), f"{col} in {', '.join(ids)}")
    if (
        v.self_col
        and v.self_col not in used
        and re.search(r"\b(my|mine|i|me)\b", q)
        and not re.search(r"\bmy (team|department|reports)\b", q)
    ):
        add(v.self_col, "=", user.employee_id, "own records")
    if v.team_col and re.search(r"\bmy team\b", q):
        teams = sorted(p.split(":", 1)[1] for p in user.principals if p.startswith("team_mgmt:"))
        if teams:
            add(v.team_col, "IN", tuple(teams), "my team")
    dept_col = v.group_cols.get("department")
    if dept_col and dept_col not in spec.group_by:
        if re.search(r"\bmy department\b", q):
            add(dept_col, "=", user.department, f"department = {user.department}")
        else:
            for d, names in DEPARTMENTS.items():
                if (
                    any(_word(q, n) for n in names)
                    and not _word(q, "it_")
                    and _dept_mention_ok(q, d)
                ):
                    add(dept_col, "=", d, f"department = {d}")
                    break
    off_col = v.group_cols.get("office")
    if off_col and off_col not in spec.group_by:
        for code, names in OFFICES.items():
            if any(_word(q, n) for n in names) or re.search(rf"\b{code.lower()}\b office", q):
                add(off_col, "=", code, f"office = {code}")
                break
    if v.quarter_col and v.quarter_col not in spec.group_by:
        quarters = sorted({qv for w, qv in QUARTER_WORDS.items() if _word(q, w)})
        if re.search(r"\bh1\b|first half", q):
            quarters = ["Q1", "Q2"]
        if len(quarters) == 1:
            add(v.quarter_col, "=", quarters[0], f"fiscal quarter = {quarters[0]}")
        elif len(quarters) > 1:
            add(v.quarter_col, "IN", tuple(quarters), f"fiscal quarters {', '.join(quarters)}")
    months = [(name, num) for name, num in MONTHS.items() if _word(q, name)]
    if len(months) == 1 and (v.date_col or v.month_col):
        _name, num = months[0]
        year = 2027 if num <= 3 else 2026
        ym = f"{year}-{num:02d}"
        col = v.month_col or f"substr({v.date_col}, 1, 7)"
        if not (v.month_col and v.month_col in spec.group_by):
            add(col, "=", ym, f"month = {ym}")
    for col in v.match_cols:
        if col in used or col in spec.group_by:
            continue
        values = sorted(distinct.get(col, []), key=len, reverse=True)
        for val in values:
            if len(val) >= 2 and _value_in(q, val):
                if (
                    col == "status"
                    and val.lower() == "open"
                    and re.search(r"\bopen(ed)? (in|on|during)", q)
                ):
                    continue
                if col.endswith("currency") and re.search(rf"\bin {re.escape(val.lower())}\b", q):
                    # "total payroll in INR" names the unit of the answer (the *_inr measure),
                    # not a filter: London pays in GBP, so a currency filter returned nothing.
                    continue
                add(col, "=", val, f"{col} = {val}")
                break
    g = re.search(r"\bgrade (l[1-5])\b|\b(l[1-5]) (?:employees|staff|grade)", q)
    if "grade" in v.group_cols and "grade" not in spec.group_by and g:
        val = (g.group(1) or g.group(2)).upper()
        add("grade", "=", val, f"grade = {val}")
    amt = re.search(
        r"\b(over|above|more than|greater than|exceeding|at least|below|under|less than)\s+"
        r"(?:inr|rs\.?|₹)?\s*([\d,]+(?:\.\d+)?)\s*(lakh|crore)?",
        q,
    )
    measure = spec.measure if spec.measure and spec.measure.isidentifier() else None
    measure = measure or (
        v.default_measure if v.default_measure and v.default_measure.isidentifier() else None
    )
    if amt and measure:
        n = float(amt.group(2).replace(",", ""))
        n *= {"lakh": 1e5, "crore": 1e7}.get(amt.group(3) or "", 1)
        op = (
            ">"
            if amt.group(1) in ("over", "above", "more than", "greater than", "exceeding")
            else (">=" if amt.group(1) == "at least" else "<")
        )
        add(
            measure,
            op,
            int(n) if n.is_integer() else n,
            f"{measure} {op} {int(n) if n.is_integer() else n}",
        )
    if spec.dataset == "it_tickets" and re.search(
        r"breach|missed (?:the )?sla|not met|outside sla", q
    ):
        add("sla_met", "=", "no", "SLA not met")
    if (
        spec.dataset == "client_sla"
        and re.search(r"service credit", q)
        and "service_credit_due" not in used
    ):
        add("service_credit_due", "=", "yes", "service credit due")


def _dept_mention_ok(q: str, dept: str) -> bool:
    # "IT" is also a pronoun: require an IT-specific phrase or upper-case usage context.
    if dept == "it":
        return bool(
            re.search(r"\b(it (?:&|and) engineering|it department|it team|engineering)\b", q)
        )
    return not (dept == "operations" and re.search(r"\bservice desk\b", q))


def build_sql(spec: QuerySpec) -> tuple[str, tuple[Any, ...]]:
    """Compose SQL from a spec; every value is a bound parameter."""
    v = VOCAB.get(spec.dataset)
    params: list[Any] = []
    where: list[str] = []
    for expr, op, val in spec.filters:
        if op == "IN":
            where.append(f"{expr} IN ({', '.join('?' for _ in val)})")
            params.extend(val)
        else:
            where.append(f"{expr} {op} ?")
            params.append(val)
    w = (" WHERE " + " AND ".join(where)) if where else ""
    if spec.dataset == "payroll_summary":
        summary_cols = (
            "department, grade, headcount, total_monthly_gross_inr, avg_monthly_gross_inr, "
            "suppressed"
        )
        return f"SELECT {summary_cols} FROM payroll_summary{w} ORDER BY department, grade", tuple(
            params
        )
    assert v is not None
    gb = ", ".join(spec.group_by)
    if spec.agg == "list":
        cols = list(v.list_cols)
        order = ""
        if spec.order_desc is not None and spec.measure:
            order = f" ORDER BY {spec.measure} {'DESC' if spec.order_desc else 'ASC'}"
            if spec.measure not in cols:
                cols.append(spec.measure)
        lim = f" LIMIT {spec.limit}" if spec.limit else ""
        return f"SELECT {', '.join(cols)} FROM {spec.dataset}{w}{order}{lim}", tuple(params)
    if spec.agg == "count":
        val = "COUNT(*)"
    elif spec.agg == "raw":
        val = str(spec.measure)
    else:
        val = f"{spec.agg.upper()}({spec.measure})"
        if spec.agg == "avg":
            val = f"ROUND({val}, 2)"
    select = f"{gb + ', ' if gb else ''}{val} AS value"
    if spec.agg in ("sum", "avg", "raw"):
        select += ", COUNT(*) AS records"
    sql = f"SELECT {select} FROM {spec.dataset}{w}"
    if gb:
        sql += f" GROUP BY {gb}"
        if spec.order_desc is not None:
            sql += f" ORDER BY value {'DESC' if spec.order_desc else 'ASC'}"
        else:
            sql += f" ORDER BY {gb}"
        if spec.limit:
            sql += f" LIMIT {spec.limit}"
    return sql, tuple(params)


# Capitalised words that are question syntax or units, never record constraints.
_NEUTRAL_CAPS = {
    "how",
    "what",
    "which",
    "who",
    "when",
    "where",
    "is",
    "are",
    "was",
    "were",
    "does",
    "do",
    "did",
    "can",
    "the",
    "and",
    "list",
    "show",
    "give",
    "tell",
    "inr",
    "i",
    "my",
    "in",
    "for",
    "of",
    "on",
}


def unconsumed_entities(raw: str, spec: QuerySpec) -> list[str]:
    """Named entities in the question that no filter of `spec` uses ("Om Bose", "Dubai").

    Why: the template parser ignores words it does not know, so "How many leave days did Om Bose
    take?" became a count of ALL earned-leave records and "laptops due in the Dubai office" a
    count of all offices. A query that silently drops a constraint answers a different question;
    the caller must not answer it from SQL (P5 corrective pass)."""
    used = " ".join(spec.labels + [str(v) for _e, _op, v in spec.filters]).lower()
    for code, names in OFFICES.items():
        if code.lower() in used:
            used += " " + " ".join(names)
    for dept, names in DEPARTMENTS.items():
        if f"= {dept}" in used:
            used += " " + " ".join(names)
    used += " " + " ".join(MONTHS)
    # Period words are constraints: consumed only when a quarter filter applied them.
    if "q1, q2" in used:
        used += " h1"
    if "q3, q4" in used:
        used += " h2"
    # Words that name the dataset itself ("IT tickets", "client SLA") are not constraints.
    vocab = VOCAB.get(spec.dataset)
    used += " " + spec.dataset.replace("_", " ")
    if vocab is not None:
        used += " " + " ".join(vocab.triggers) + " " + vocab.noun
    # Capitalised names plus period tokens (H1, Q3). Fiscal-year tokens are not checked: the
    # snapshot covers one fiscal year (documented limitation).
    words = re.findall(r"\b(?:[A-Z][A-Za-z]+|[HQhq][1-4])\b", raw)
    out = []
    for i, w in enumerate(words):
        lw = w.lower()
        if lw in _NEUTRAL_CAPS or (i == 0 and raw.lstrip().startswith(w)):
            continue
        if re.search(rf"\b{re.escape(lw)}\b", used):
            continue
        out.append(w)
    return out
