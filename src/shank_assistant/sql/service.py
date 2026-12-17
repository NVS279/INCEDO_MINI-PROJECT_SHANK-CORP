"""Structured-data answers: question -> spec -> validated SQL -> scoped result -> answer + citation.

The answer text is composed DETERMINISTICALLY from the result (spec 02-D: calculations in SQL /
Python, never the LLM), so there is nothing for a generator to hallucinate. The citation records
the snapshot, datasets, the authorization basis, the SQL (placeholders + bound values), the result
hash and the displayed rows; viewing it later RE-EXECUTES the query under the viewer's current
entitlements (sql_citation_view) instead of trusting stored rows.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any

from shank_assistant.auth.data_access import DATASETS, RowKind
from shank_assistant.auth.identity import UserContext
from shank_assistant.core.errors import AccessDenied
from shank_assistant.corpus.facts import inr
from shank_assistant.sql.nl2sql import (
    VOCAB,
    QuerySpec,
    build_sql,
    data_clause,
    detect_dataset,
    parse,
    unconsumed_entities,
)
from shank_assistant.sql.sandbox import SqlResult, SqlSandbox, SqlTimeout
from shank_assistant.sql.validator import SqlRejected

PARTIAL_TEXT = (
    "That question covers records beyond your access. I can answer it for your own records "
    "(for example, 'my expense claims')."
)
SELF_CUE = re.compile(r"\b(my|mine|i|me|my team)\b", re.I)
DENIED_TEXT = (
    "I can't show that data: it is outside the records your access allows. If you need it, "
    "request access from the data owner."
)
# The question asks for rows, not one value: only then may the answer be a listing.
LIST_CUE = re.compile(
    r"\b(list|show|which|who|what are|what were|my|mine|details|records|names?|ids?)\b", re.I
)
UNSUPPORTED_TEXT = "I couldn't turn this into a supported data query."
EMPTY_TEXT = "No records match these conditions within the data you are authorized to see."
LABELS = {
    "amount_inr": "amount (INR)",
    "gross_inr": "gross pay (INR)",
    "budget_inr": "budget (INR)",
    "actual_inr": "actual spend (INR)",
    "cost_inr": "cost (INR)",
    "weighted_amount_inr": "weighted amount (INR)",
    "resolution_hours": "resolution time (hours)",
    "response_minutes": "response time (minutes)",
    "attainment_pct": "first-response attainment (%)",
    "days": "leave days",
    "tickets": "tickets",
    "SUM(actual_inr) - SUM(budget_inr)": "budget variance (actual minus budget, INR)",
}


@dataclass
class SqlAnswer:
    status: str  # answered | empty | denied | unsupported | error
    text: str
    result: SqlResult | None = None
    spec: QuerySpec | None = None
    dataset: str | None = None
    path: str = "template"
    reason: str = ""
    citation: dict[str, Any] = field(default_factory=dict)


def _money(col: str) -> bool:
    return "_inr" in col


def fmt_cell(col: str, v: Any) -> str:
    if v is None:
        return "—"
    if isinstance(v, float | int) and not isinstance(v, bool) and _money(col):
        return inr(v, 2 if isinstance(v, float) and not float(v).is_integer() else 0)
    if isinstance(v, float):
        return f"{v:,.2f}".rstrip("0").rstrip(".") if not v.is_integer() else f"{int(v):,}"
    return str(v)


class SqlAnswerService:
    def __init__(self, sandbox: SqlSandbox, display_rows: int = 25) -> None:
        self.sandbox = sandbox
        self.display_rows = display_rows
        self._distinct: dict[str, dict[str, list[str]]] | None = None

    def distinct_values(self) -> dict[str, dict[str, list[str]]]:
        """Distinct values of the non-sensitive categorical columns (trusted read, cached)."""
        if self._distinct is None:
            out: dict[str, dict[str, list[str]]] = {}
            con = sqlite3.connect(f"file:{self.sandbox.db_path.as_posix()}?mode=ro", uri=True)
            try:
                for ds, v in VOCAB.items():
                    cols: dict[str, list[str]] = {}
                    for c in v.match_cols:
                        rows = con.execute(
                            f'SELECT DISTINCT "{c}" FROM "t_{ds}" WHERE "{c}" IS NOT NULL LIMIT 60'
                        ).fetchall()
                        cols[c] = sorted(str(r[0]) for r in rows if str(r[0]).strip())
                    out[ds] = cols
            finally:
                con.close()
            self._distinct = out
        return self._distinct

    def answer(self, question: str, user: UserContext) -> SqlAnswer:
        scopes = self.sandbox.scopes(user)
        readable = set(scopes)
        # Compound question: parse only the clause about records (mixed SQL + document answers).
        question = data_clause(question, set(DATASETS))
        wanted = detect_dataset(question, set(DATASETS))
        if wanted is None:
            return SqlAnswer("unsupported", UNSUPPORTED_TEXT, reason="no_dataset")
        if (
            wanted == "payroll"
            and "payroll_summary" in readable
            and ("payroll" not in readable or scopes["payroll"].kind is not RowKind.ALL)
            and not SELF_CUE.search(question)
        ):
            wanted = "payroll_summary"  # aggregate view for heads; individual pay stays hidden
            readable = readable - {"payroll"}
        if wanted not in readable:
            return SqlAnswer("denied", DENIED_TEXT, dataset=wanted, reason="dataset_not_authorized")
        spec = parse(question, user, readable, self.distinct_values())
        if spec is None:
            return SqlAnswer("unsupported", UNSUPPORTED_TEXT, dataset=wanted, reason="no_template")
        if spec.agg == "list" and not LIST_CUE.search(question):
            # "What was Silver attainment in April?" asks for a value; a row listing would
            # answer a different question. Documents (own ACL) answer it instead.
            return SqlAnswer(
                "unsupported", UNSUPPORTED_TEXT, dataset=wanted, reason="value_not_computable"
            )
        if unconsumed_entities(question, spec):
            # A named constraint the template cannot apply: answering would silently answer a
            # broader question. Not a denial - the caller may use documents (their own ACL).
            return SqlAnswer(
                "unsupported", UNSUPPORTED_TEXT, dataset=wanted, reason="unconsumed_entity"
            )
        scope = scopes[spec.dataset]
        if scope.kind is RowKind.EMPLOYEES:
            # Self/team-scoped users get an answer only when the question is about their own
            # (or managed team's) records: a company-wide question answered from 2 own rows
            # would silently mislead.
            ids = {
                v for e, op, v in spec.filters if e == VOCAB[spec.dataset].self_col and op == "="
            }
            if not (
                any(lb in ("own records", "my team") for lb in spec.labels)
                or (ids and ids <= scope.values)
            ):
                return SqlAnswer(
                    "denied", PARTIAL_TEXT, spec=spec, dataset=wanted, reason="partial_scope"
                )
        elif scope.kind is RowKind.DEPARTMENTS:
            dcol = DATASETS[spec.dataset].department_column
            named = {v for e, op, v in spec.filters if e == dcol}
            if named - scope.values:
                return SqlAnswer(
                    "denied", DENIED_TEXT, spec=spec, dataset=wanted, reason="other_department"
                )
            if not named and dcol:
                depts = tuple(sorted(scope.values))
                spec.filters.append((dcol, "IN", depts))
                spec.labels.append("your department")
        sql, params = build_sql(spec)
        try:
            res = self.sandbox.execute(user, sql, params, trusted_template=True)
        except (SqlRejected, AccessDenied):
            return SqlAnswer(
                "denied", DENIED_TEXT, spec=spec, dataset=wanted, reason="sql_rejected"
            )
        except SqlTimeout:
            return SqlAnswer("error", "That data query took too long.", spec=spec, reason="timeout")
        text = self._compose(spec, res)
        status = "answered" if res.rows and not _all_null(res) else "empty"
        if status == "empty":
            text = EMPTY_TEXT
        return SqlAnswer(status, text, res, spec, wanted, citation=self.citation(1, spec, res))

    def citation(self, number: int, spec: QuerySpec, res: SqlResult) -> dict[str, Any]:
        shown = res.rows[: self.display_rows]
        return {
            "number": number,
            "source_type": "sql",
            "snapshot_id": res.snapshot_id,
            "datasets": list(res.datasets),
            "scope": [f"{d}: {b}" for d, b in res.scopes],
            "classification": res.classification,
            "sql": res.sql,
            "params": list(res.params),  # JSON scalars, re-bound verbatim on view
            "filters": list(spec.labels),
            "columns": list(res.columns),
            "rows": [[fmt_cell(c, v) for c, v in zip(res.columns, r, strict=True)] for r in shown],
            "row_count": len(res.rows),
            "truncated": res.truncated or len(res.rows) > len(shown),
            "result_hash": res.result_hash,
        }

    def _compose(self, spec: QuerySpec, res: SqlResult) -> str:
        noun = VOCAB[spec.dataset].noun if spec.dataset in VOCAB else "payroll summary cells"
        scope = "; ".join(sorted({b for _, b in res.scopes}))
        cond = f" ({'; '.join(spec.labels)})" if spec.labels else ""
        where = f" Scope: {scope}." if scope else ""
        cols = res.columns
        if spec.dataset == "payroll_summary":
            hidden = sum(1 for r in res.rows if r[-1] == "yes")
            note = f" {hidden} cell(s) with fewer than 5 people are suppressed." if hidden else ""
            cells = len(res.rows)
            return (
                f"Payroll summary for November 2026{cond}: {cells} department-grade cells."
                f"{note}{where}"
            )
        if spec.agg == "list":
            more = " (more rows exist than shown)" if res.truncated else ""
            return f"Found {len(res.rows)} {noun}{cond}{more}.{where}"
        mlabel = LABELS.get(str(spec.measure), str(spec.measure or ""))
        if spec.group_by:
            gcols = cols[: len(spec.group_by)]
            first = res.rows[0]
            lead = ", ".join(f"{c} {fmt_cell(c, v)}" for c, v in zip(gcols, first, strict=False))
            val = fmt_cell("value_inr" if _money(str(spec.measure)) else "value", first[len(gcols)])
            word = {"count": "count", "sum": "total", "avg": "average", "raw": ""}.get(
                spec.agg, spec.agg
            )
            what = word if spec.agg == "count" else f"{word} {mlabel}".strip()
            if spec.order_desc is not None and spec.limit == 1:
                rank = "highest" if spec.order_desc else "lowest"
                return f"{lead} has the {rank} {what}: {val}{cond}.{where}"
            groups = ", ".join(gcols)
            return (
                f"{what.capitalize()} of {noun} by {groups}{cond}: {len(res.rows)} groups; "
                f"see the table.{where}"
            )
        row = res.rows[0]
        if spec.agg == "count":
            return f"There are {fmt_cell('value', row[0])} {noun}{cond}.{where}"
        val = fmt_cell("value_inr" if _money(str(spec.measure)) else "value", row[0])
        n = row[1] if len(row) > 1 else None
        basis = f" across {n} {noun}" if n is not None else ""
        kind = {
            "sum": "Total",
            "avg": "Average",
            "raw": "Result:",
            "max": "Maximum",
            "min": "Minimum",
        }[spec.agg]
        sep = " "
        label = "" if spec.agg == "raw" else f"{mlabel} "
        unit = "%" if spec.measure and "100.0" in spec.measure else ""
        return f"{kind}{sep}{label}= {val}{unit}{basis}{cond}.{where}".replace(
            "Result: = ", "Result: "
        )


def _all_null(res: SqlResult) -> bool:
    return len(res.rows) == 1 and all(v is None for v in res.rows[0][:1])


def sql_citation_view(
    sandbox: SqlSandbox, user: UserContext, cite: dict[str, Any], display_rows: int = 25
) -> dict[str, Any]:
    """Re-execute a stored SQL citation under the CURRENT user (re-authorization). Raises
    SqlRejected/AccessDenied when the user lost access; marks `stale` when the result changed."""
    params: list[Any] = [p for p in cite.get("params", []) if isinstance(p, str | int | float)]
    res = sandbox.execute(user, str(cite["sql"]), params, trusted_template=True)
    shown = res.rows[:display_rows]
    return {
        "number": cite["number"],
        "snapshot_id": res.snapshot_id,
        "datasets": list(res.datasets),
        "scope": [f"{d}: {b}" for d, b in res.scopes],
        "classification": res.classification,
        "sql": res.sql,
        "params": list(res.params),  # JSON scalars, re-bound verbatim on view
        "filters": cite.get("filters", []),
        "columns": list(res.columns),
        "rows": [[fmt_cell(c, v) for c, v in zip(res.columns, r, strict=True)] for r in shown],
        "row_count": len(res.rows),
        "truncated": res.truncated or len(res.rows) > len(shown),
        "result_hash": res.result_hash,
        "stale": res.result_hash != cite.get("result_hash"),
    }
