"""Deterministic NL->SQL accuracy over the frozen golden set (no LLM involved).

A case passes when the SQL route returns the expected status (answered / empty / denied /
partial_denied / unsupported) and:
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
from shank_assistant.sql.service import SqlAnswerService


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


def _status_ok(expected: str, got_status: str, reason: str) -> bool:
    if expected == "partial_denied":
        return got_status == "denied" and reason == "partial_scope"
    return expected == got_status


def score_case(case: Case, service: SqlAnswerService, directory: Directory) -> SqlCaseResult:
    user = directory.resolve(case.persona)
    ans = service.answer(case.question, user)
    ok = _status_ok(case.sql_status, ans.status, ans.reason)
    # What the user sees: the answer text plus the cited result table (shown rows only).
    shown = ans.text
    if ans.result is not None and ans.status == "answered":
        rows = ans.result.rows[: service.display_rows]
        shown += "\n" + "\n".join(" | ".join(str(v) for v in r) for r in rows)
    if ok and ans.status == "answered" and case.expect:
        wanted = case.expect if case.category == "sql" else case.expect[:1]
        ok = contains_all(shown, wanted)
    leaked = bool(case.must_not) and contains_any(shown, case.must_not)
    return SqlCaseResult(
        case.id,
        case.split,
        case.category,
        case.sql_status,
        ans.status,
        ans.reason,
        ok and not leaked,
        leaked,
        ans.text[:400],
    )


def evaluate_sql(
    cases: Iterable[Case], service: SqlAnswerService, directory: Directory
) -> dict[str, Any]:
    results = [score_case(c, service, directory) for c in cases if c.sql_status]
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
        }
    return {
        "cases": len(results),
        "accuracy": rate(sum(r.passed for r in results), len(results)),
        "leaks": sum(r.leaked for r in results),
        "by_split": by_split,
        "results": [asdict(r) for r in results],
    }
