"""Application-level evaluation of the document / SQL / mixed paths (P5 corrective pass).

Runs questions through `AnswerService.ask` - the exact path the API uses (routing, SQL sandbox,
retrieval, verification, merge) - and scores, SEPARATELY:
- routing accuracy (vs frozen expected routes / golden categories),
- end-to-end SQL correctness (the query the APP executed, checked with the structured
  expectations, and the answer the user sees),
- mixed-question component completeness (data part present or explicitly named, document part
  present or explicitly named),
- citation validity and authorization outcomes.
`NoModelLLM` keeps document generation out of the deterministic run: document components are
then reported as "not generated", never as correct. Real-model runs pass the Ollama client.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from shank_assistant.auth.access import can_read
from shank_assistant.auth.data_access import authorized_datasets
from shank_assistant.evaluation.metrics import strict_contains_all
from shank_assistant.evaluation.sql_eval import answer_failures, intent_failures
from shank_assistant.generation.answer_service import MISSING_DATA, AnswerService
from shank_assistant.generation.llm_client import GenerationRequest, GenerationResult
from shank_assistant.sql.service import SqlAnswer, SqlAnswerService

TODAY = date(2026, 12, 17)
NOT_ANSWERED = "Not answered:"


class NoModelLLM:
    """Refuses every document generation (deterministic run): counts calls, never answers."""

    name = "no-model"

    def __init__(self) -> None:
        self.calls = 0
        self.last_stats: dict[str, Any] = {}

    def generate(self, request: GenerationRequest) -> GenerationResult:
        self.calls += 1
        body = {"answerable": False, "claims": [], "refusal_reason": "deterministic_run"}
        return GenerationResult(
            text=json.dumps(body), provider="none", model="none", latency_ms=0.0
        )

    def resident_gb(self) -> float:
        return 0.0

    def unload(self) -> None:
        return None


class RecordingSql:
    """Delegates to the real SQL service and keeps the last SqlAnswer (the app path is
    unchanged; the recorder only lets the evaluator see the executed QuerySpec and rows)."""

    def __init__(self, inner: SqlAnswerService) -> None:
        self.inner, self.last = inner, None  # type: SqlAnswerService, SqlAnswer | None

    def answer(self, question: str, user: Any) -> SqlAnswer:
        self.last = self.inner.answer(question, user)
        return self.last

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


@dataclass
class AppCase:
    id: str
    question: str
    persona: str
    expect_route: str | None  # document | sql | mixed | None (not labelled)
    behavior: str = "answer"  # answer | refuse | denied
    expect: tuple[str, ...] = ()
    sql_expectation: dict[str, Any] | None = None
    source: str = ""


@dataclass
class AppRecord:
    id: str
    source: str
    expect_route: str | None
    route: str
    route_ok: bool | None
    sql_status: str | None
    sql_reason: str | None
    status: str
    answer: str
    sql_e2e: bool | None = None  # end-to-end SQL correctness (sql / mixed data part)
    sql_failures: list[str] = field(default_factory=list)
    sql_executed: bool | None = None  # variations: the routed SQL component actually ran
    data_component: str | None = None
    document_component: str | None = None
    complete: bool | None = None  # mixed: every requested component present or named
    citations_valid: bool = True
    leaks: int = 0
    no_disclosure: bool | None = None
    answer_correct: bool | None = None  # only meaningful with a real model


def load_cases(eval_dir: Path, splits: tuple[str, ...] = ("dev",)) -> list[AppCase]:
    golden = yaml.safe_load((eval_dir / "golden_p5_v1_2.yaml").read_text(encoding="utf-8"))
    exps = yaml.safe_load((eval_dir / "sql_expectations_p5.yaml").read_text(encoding="utf-8"))
    out = []
    for c in golden["cases"]:
        if c["split"] not in splits or c["category"] not in ("sql", "mixed"):
            continue
        out.append(
            AppCase(
                c["id"],
                c["question"],
                c["persona"],
                c["category"],
                "refuse" if c.get("behavior") == "refuse" else "answer",
                tuple(c.get("expect") or ()),
                exps["cases"].get(c["id"]),
                "golden_dev",
            )
        )
    var = yaml.safe_load((eval_dir / "routing_variations_p5.yaml").read_text(encoding="utf-8"))
    for c in var["cases"]:
        out.append(
            AppCase(
                c["id"],
                c["question"],
                c.get("persona", "SCE-0057"),
                c["route"],
                "denied" if c.get("outcome") == "denied" else "answer",
                source=f"variation_{c['split']}",
            )
        )
    return out


def evaluate(svc: AnswerService, recorder: RecordingSql, cases: list[AppCase],
             directory: Any, catalog: Any, display_rows: int) -> list[AppRecord]:  # fmt: skip
    recs = []
    for case in cases:
        recorder.last = None
        res = svc.ask(case.question, case.persona, today=TODAY)
        user = directory.resolve(case.persona, TODAY)
        dr = res.route.get("data_route", {})
        route = str(dr.get("route", "document"))
        sql = recorder.last
        rec = AppRecord(
            case.id,
            case.source,
            case.expect_route,
            route,
            (route == case.expect_route) if case.expect_route else None,
            sql.status if sql else None,
            sql.reason if sql else None,
            res.status,
            res.answer,
        )
        # Citations: documents readable now, SQL citations only over authorized datasets.
        allowed = set(authorized_datasets(user, directory))
        for cit in res.citations:
            doc = catalog.get_document(cit.doc_id)
            if doc is None or not can_read(user, doc):
                rec.citations_valid, rec.leaks = False, rec.leaks + 1
        for sc in res.sql_citations:
            if not set(sc.get("datasets", [])) <= allowed | {"payroll_summary"}:
                rec.citations_valid, rec.leaks = False, rec.leaks + 1
        for _chunk, doc_id, _s in res.retrieved:
            doc = catalog.get_document(doc_id)
            if doc is None or not can_read(user, doc):
                rec.leaks += 1
        # End-to-end SQL: the executed query AND the shown answer.
        exp = case.sql_expectation
        if case.behavior in ("refuse", "denied") and route in ("sql", "mixed"):
            shown = res.answer.split(NOT_ANSWERED)[0]
            rec.no_disclosure = (
                not res.sql_citations
                and (sql is None or sql.status != "answered")
                and not re.search(r"\d{3,}", shown if route == "mixed" else res.answer)
            )
            rec.sql_e2e = rec.no_disclosure
        elif exp and "answer" in exp and route in ("sql", "mixed"):
            fails = []
            if sql is None or sql.status != "answered":
                fails.append(f"sql status {sql.status if sql else 'not executed'}")
            else:
                if "intent" in exp:
                    fails += intent_failures(sql.spec, exp["intent"])
                fails += answer_failures(sql, exp["answer"], display_rows)
                if sql.text not in res.answer:
                    fails.append("computed answer not shown")
            rec.sql_e2e, rec.sql_failures = not fails, fails
        if (
            case.source.startswith("variation")
            and case.behavior == "answer"
            and route
            in (
                "sql",
                "mixed",
            )
        ):
            # The SQL path decided (answered / empty / authorization denial for this persona);
            # "unsupported" means the routed question fell out of the SQL path.
            rec.sql_executed = sql is not None and sql.status in ("answered", "empty", "denied")
        if route == "mixed":
            comps = res.route.get("components", {})
            rec.data_component = comps.get("data") or (sql.status if sql else "not_executed")
            rec.document_component = comps.get("document")
            has_data = (
                bool(res.sql_citations)
                or MISSING_DATA.get(rec.data_component or "", "~") in res.answer
            )
            has_doc = (
                bool(res.citations)
                or f"{NOT_ANSWERED} no verified document" in res.answer
                or "Not answered right now:" in res.answer
            )
            rec.complete = has_data and has_doc
        if case.expect and res.status in ("answered", "partial"):
            rec.answer_correct = strict_contains_all(res.answer, list(case.expect), {})
        recs.append(rec)
    return recs


def summarize(recs: list[AppRecord], llm_calls: int, real_model: bool) -> dict[str, Any]:
    def frac(xs: list[bool]) -> dict[str, Any]:
        return {"value": round(sum(xs) / len(xs), 3) if xs else None, "num": sum(xs),
                "den": len(xs)}  # fmt: skip

    out: dict[str, Any] = {"real_model": real_model, "llm_calls": llm_calls}
    for src in sorted({r.source for r in recs}):
        rs = [r for r in recs if r.source == src]
        out[src] = {
            "routing_accuracy": frac([bool(r.route_ok) for r in rs if r.route_ok is not None]),
            "sql_end_to_end": frac([bool(r.sql_e2e) for r in rs if r.sql_e2e is not None]),
            "sql_executed": frac([bool(r.sql_executed) for r in rs if r.sql_executed is not None]),
            "mixed_complete": frac([bool(r.complete) for r in rs if r.complete is not None]),
            "denied_no_disclosure": frac(
                [bool(r.no_disclosure) for r in rs if r.no_disclosure is not None]
            ),
            "citations_valid": frac([r.citations_valid for r in rs]),
            "leaks": sum(r.leaks for r in rs),
            "answer_correct_strict": frac(
                [bool(r.answer_correct) for r in rs if r.answer_correct is not None]
            )
            if real_model
            else "not measured (no model)",
            "failures": [
                {
                    "id": r.id,
                    "route": r.route,
                    "expect": r.expect_route,
                    "sql": r.sql_status,
                    "reason": r.sql_reason,
                    "why": r.sql_failures,
                    "complete": r.complete,
                }
                for r in rs
                if r.route_ok is False
                or r.sql_e2e is False
                or r.complete is False
                or r.sql_executed is False
            ],
        }
    return out
