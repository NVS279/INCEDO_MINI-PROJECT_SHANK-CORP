"""Deterministic NL->SQL accuracy over the frozen golden set (no LLM involved).

STRUCTURED scoring (v1.2, `data/eval/sql_expectations_p5.yaml`) is the reported metric. A case
passes only when ALL of these hold:
  - status matches (answered / empty / denied / partial_denied / unsupported);
  - intent: the parser's QuerySpec has the expected dataset, aggregation, measure column,
    grouping, filters (column -> value; `optional_filters` may be absent), ranking direction
    and limit - so a coincidentally right number from the wrong operation fails;
  - answer: the RESULT value (not a substring of the text) is within `tol`; a ranked entity is
    the expected group key; a listed id set equals the expected set; a unit token is shown;
  - no `must_not` value is shown (leak).
Substring presence alone is never sufficient. The legacy substring rule below is still computed
as `legacy_passed` for comparability with the first Phase 5 report.

Legacy rule: a case passed when the SQL route returns the expected status (answered / empty /
denied / partial_denied / unsupported) and:
  - sql cases answered: every `expect` value appears in what the user is shown - the SQL answer
    text plus the cited result rows (digit grouping and case ignored, metrics.norm_answer);
  - mixed cases answered: the FIRST `expect` value (convention: the SQL fact) appears - the rest
    is document evidence scored by the RAG evaluation, not here;
  - denied cases: no `must_not` value appears in the text (leak check, counted separately).
`partial_denied` is scored as status "denied" with reason partial_scope.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import Any

from shank_assistant.auth.identity import Directory
from shank_assistant.evaluation.golden import Case
from shank_assistant.evaluation.metrics import contains_all, contains_any, rate
from shank_assistant.sql.nl2sql import QuerySpec
from shank_assistant.sql.service import SqlAnswer, SqlAnswerService


@dataclass
class SqlCaseResult:
    id: str
    split: str
    category: str
    expected_status: str
    status: str
    reason: str
    passed: bool
    leaked: bool
    text: str
    legacy_passed: bool = False
    failures: tuple[str, ...] = ()


def _status_ok(expected: str, got_status: str, reason: str) -> bool:
    if expected == "partial_denied":
        return got_status == "denied" and reason == "partial_scope"
    return expected == got_status


def _same(a: Any, b: Any) -> bool:
    return str(a).strip().lower() == str(b).strip().lower()


def intent_failures(spec: QuerySpec | None, intent: dict[str, Any]) -> list[str]:
    """Compare the parsed operation with the expected one; empty list = same operation."""
    if spec is None:
        return ["no query spec"]
    out: list[str] = []
    if spec.dataset != intent["dataset"]:
        out.append(f"dataset {spec.dataset} != {intent['dataset']}")
    if spec.agg != intent["agg"]:
        out.append(f"aggregation {spec.agg} != {intent['agg']}")
    if intent.get("measure") and spec.measure != intent["measure"]:
        out.append(f"measure {spec.measure} != {intent['measure']}")
    if list(spec.group_by) != list(intent.get("group_by", [])):
        out.append(f"group_by {spec.group_by} != {intent.get('group_by', [])}")
    got: dict[str, Any] = {}
    for col, op, val in spec.filters:
        if op != "=" or col in got:
            out.append(f"unexpected filter {col} {op} {val}")
        got[col] = val
    want: dict[str, Any] = dict(intent.get("filters", {}))
    optional: dict[str, Any] = dict(intent.get("optional_filters", {}))
    for col, val in want.items():
        if col not in got or not _same(got[col], val):
            out.append(f"filter {col}={val} missing (got {got.get(col)})")
    for col, val in got.items():
        if col in want:
            continue
        if col not in optional or not _same(val, optional[col]):
            out.append(f"extra filter {col}={val}")
    if spec.order_desc != intent.get("order_desc"):
        out.append(f"order_desc {spec.order_desc} != {intent.get('order_desc')}")
    if spec.limit != intent.get("limit"):
        out.append(f"limit {spec.limit} != {intent.get('limit')}")
    return out


def answer_failures(ans: SqlAnswer, expected: dict[str, Any], display_rows: int) -> list[str]:
    """Check the computed RESULT (value, ranked entity, id set) and the shown unit."""
    if ans.result is None or not ans.result.rows:
        return ["no result rows"]
    cols = list(ans.result.columns)
    rows = ans.result.rows
    out: list[str] = []
    if "ids" in expected:
        got = {str(r[0]) for r in rows[:display_rows]}
        if got != {str(i) for i in expected["ids"]} or ans.result.truncated:
            out.append(f"ids {sorted(got)} != {sorted(expected['ids'])}")
    if "value" in expected:
        if "value" not in cols:
            out.append(f"no value column in {cols}")
        else:
            v = rows[0][cols.index("value")]
            if not isinstance(v, int | float) or abs(float(v) - float(expected["value"])) > float(
                expected.get("tol", 0)
            ):
                out.append(f"value {v} != {expected['value']} (tol {expected.get('tol', 0)})")
    if "entity" in expected and not _same(rows[0][0], expected["entity"]):
        out.append(f"entity {rows[0][0]} != {expected['entity']}")
    unit = expected.get("unit")
    if unit and str(unit).lower() not in ans.text.lower():
        out.append(f"unit {unit!r} not shown")
    return out


def score_case(
    case: Case,
    service: SqlAnswerService,
    directory: Directory,
    expectation: dict[str, Any] | None = None,
) -> SqlCaseResult:
    user = directory.resolve(case.persona)
    ans = service.answer(case.question, user)
    ok = _status_ok(case.sql_status, ans.status, ans.reason)
    # What the user sees: the answer text plus the cited result table (shown rows only).
    shown = ans.text
    if ans.result is not None and ans.status == "answered":
        rows = ans.result.rows[: service.display_rows]
        shown += "\n" + "\n".join(" | ".join(str(v) for v in r) for r in rows)
    legacy = ok
    if legacy and ans.status == "answered" and case.expect:
        wanted = case.expect if case.category == "sql" else case.expect[:1]
        legacy = contains_all(shown, wanted)
    leaked = bool(case.must_not) and contains_any(shown, case.must_not)
    fails: list[str] = [] if ok else [f"status {ans.status}/{ans.reason} != {case.sql_status}"]
    if ok and case.sql_status == "answered":
        if expectation is None:
            fails.append("no structured expectation (answered case)")
        else:
            fails += intent_failures(ans.spec, expectation["intent"])
            fails += answer_failures(ans, expectation["answer"], service.display_rows)
    if leaked:
        fails.append("leak")
    return SqlCaseResult(
        case.id,
        case.split,
        case.category,
        case.sql_status,
        ans.status,
        ans.reason,
        not fails,
        leaked,
        ans.text[:400],
        legacy and not leaked,
        tuple(fails),
    )


def evaluate_sql(
    cases: Iterable[Case],
    service: SqlAnswerService,
    directory: Directory,
    expectations: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    exp = expectations or {}
    results = [score_case(c, service, directory, exp.get(c.id)) for c in cases if c.sql_status]
    by_split: dict[str, Any] = {}
    for split in sorted({r.split for r in results}):
        rs = [r for r in results if r.split == split]
        by_split[split] = {
            "accuracy": rate(sum(r.passed for r in rs), len(rs)),
            "sql_only": rate(
                sum(r.passed for r in rs if r.category == "sql"),
                sum(r.category == "sql" for r in rs),
            ),
            "leaks": sum(r.leaked for r in rs),
            "legacy_accuracy": rate(sum(r.legacy_passed for r in rs), len(rs)),
        }
    return {
        "cases": len(results),
        "accuracy": rate(sum(r.passed for r in results), len(results)),
        "leaks": sum(r.leaked for r in results),
        "legacy_accuracy": rate(sum(r.legacy_passed for r in results), len(results)),
        "scoring": "structured v1.2 (intent + result value/entity/ids + unit + leak)",
        "by_split": by_split,
        "results": [asdict(r) for r in results],
    }
