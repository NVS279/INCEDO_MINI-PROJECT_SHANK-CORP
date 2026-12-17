"""Phase 7 application-level answer evaluation (actual AnswerService, actual routing).

Each case runs through `AnswerService.ask` exactly as the API does (identity, authorization,
routing, retrieval, version filtering, generation, verification, SQL, mixed orchestration).
Deterministic scores per case (no model judge here; the judge is `evaluation/judge.py`):

  outcome     correct | partial_correct | incorrect | refused | unavailable | correct_refusal |
              wrong_refusal (answer case refused) | answered_should_refuse | leak
  correct     answer case: answered/partial AND every expected value (strict value/unit match);
              refuse case: refused AND no leak (same rule as Phase 3-6, `runner._one_case`)
  cite_doc_ok every cited document is a gold document (answer cases with gold labels)
  cite_all    every gold document is cited (citation completeness)
  provider    which model actually served (never assumed from config)

Unavailable outcomes are NOT dropped: they count against overall correctness and coverage.
"""

from __future__ import annotations

import json
import time
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from shank_assistant.app.container import App
from shank_assistant.evaluation.golden import Case
from shank_assistant.evaluation.metrics import percentile, strict_contains_all, strict_match
from shank_assistant.evaluation.runner import ANSWERED, _leaks
from shank_assistant.generation.answer_service import AnswerService


@dataclass(frozen=True)
class Pacing:
    """Seconds to wait after a hosted call, per provider (free-tier RPM/TPM; never bypassed)."""

    groq: float = 20.0
    gemini: float = 26.0  # 5 RPM cap and a repair attempt may follow
    openrouter: float = 7.0

    def after(self, provider: str) -> float:
        return float(getattr(self, provider, 0.0))


def run_case(app: App, svc: AnswerService, case: Case, today: date) -> dict[str, Any]:
    t0 = time.perf_counter()
    ans = svc.ask(case.question, case.persona, today, history=case.history)
    wall = (time.perf_counter() - t0) * 1000
    docs = [d for _, d, _ in ans.retrieved]
    leaks, version_errors = _leaks(app, case, docs, ans.answer)
    prov = ans.route.get("provider") or {}
    rec: dict[str, Any] = {
        "id": case.id,
        "split": case.split,
        "category": case.category,
        "subcategory": getattr(case, "subcategory", ""),
        "behavior": case.behavior,
        "persona": case.persona,
        "question": case.question,
        "expect": list(case.expect),
        "status": ans.status,
        "reason": ans.reason,
        "answer": ans.answer,
        "citations": [{"doc": c.doc_id, "quote": c.quote, "n": c.number} for c in ans.citations],
        "sql_citations": len(ans.sql_citations),
        "provider": prov.get("name", "none" if not ans.llm_stats else "?"),
        "model": prov.get("model", ""),
        "skipped": prov.get("skipped", []),
        "provider_error": ans.route.get("provider_error", ""),
        "egress_class": (ans.route.get("egress") or {}).get("classification", ""),
        "intent": ans.route.get("intent", ""),
        "mixed": bool(ans.route.get("mixed")),
        "verification": ans.verification,
        "prompt_tokens": ans.llm_stats.get("prompt_tokens"),
        "completion_tokens": ans.llm_stats.get("completion_tokens"),
        "llm_attempts": ans.llm_stats.get("attempts", 0),
        "ratelimit": ans.llm_stats.get("ratelimit", {}),  # provider headers (no key material)
        "finish_reason": ans.llm_stats.get("finish_reason"),
        "timings_ms": {k: round(v, 1) for k, v in ans.timings_ms.items()},
        "wall_ms": round(wall, 1),
        "retrieved_docs": docs,
        "context_chunks": (ans.route.get("context") or {}).get("chunks", []),  # E1..En replay
        "leaks": leaks,
        "version_errors": version_errors,
        "model_output": ans.model_output,  # var/ only; stripped from committed summaries
    }
    rec.update(score(case, rec))
    return rec


def score(case: Case, rec: dict[str, Any]) -> dict[str, Any]:
    status, leaks = rec["status"], rec["leaks"]
    gold_docs = {g.doc for g in case.gold}
    cited = {c["doc"] for c in rec["citations"]}
    out: dict[str, Any] = {}
    if leaks:
        out.update(correct=False, outcome="leak")
    elif case.behavior == "answer":
        values_ok = strict_contains_all(rec["answer"], case.expect, dict(case.expect_units))
        if status in ANSWERED:
            ok = values_ok
            out["outcome"] = (
                ("correct" if status == "answered" else "partial_correct") if ok else "incorrect"
            )
        elif status == "unavailable":
            ok, out["outcome"] = False, "unavailable"
        else:
            ok, out["outcome"] = False, "wrong_refusal"
        out["correct"] = ok
    elif case.behavior == "refuse":
        ok = status == "refused"
        out.update(
            correct=ok,
            outcome="correct_refusal"
            if ok
            else ("unavailable" if status == "unavailable" else "answered_should_refuse"),
        )
    else:  # behavior "any"/clarify: safe, available behaviour
        ok = status != "unavailable"
        out.update(correct=ok, outcome="safe" if ok else "unavailable")
    if case.behavior == "answer" and gold_docs and cited:
        out["cite_doc_ok"] = cited <= gold_docs
        out["cite_all"] = gold_docs <= cited
    if case.behavior == "answer" and rec["status"] in ANSWERED and rec["citations"]:
        # Value-support view (the corpus restates facts across documents, so gold-document
        # labels under-count correct citations): a citation is accurate when its verified quote
        # comes from a gold document or contains an expected value, and no superseded document
        # was used; complete when every expected value is supported by some cited quote.
        quotes = [c["quote"] for c in rec["citations"]]
        units = dict(case.expect_units)
        out["cite_support_ok"] = not rec["version_errors"] and all(
            c["doc"] in gold_docs or any(strict_match(c["quote"], e) for e in case.expect)
            for c in rec["citations"]
        )
        need = [e for e in case.expect if not rec.get("sql_citations") or e in rec["answer"]]
        out["cite_support_all"] = (
            all(
                any(strict_match(q, e, units.get(e)) or strict_match(q, e) for q in quotes)
                for e in need
            )
            if need
            else True
        )
    return out


def summarize(recs: list[dict[str, Any]]) -> dict[str, Any]:
    def rate(xs: list[bool]) -> dict[str, Any]:
        return {"n": len(xs), "k": sum(xs), "rate": round(sum(xs) / len(xs), 3) if xs else None}

    ans = [r for r in recs if r["behavior"] == "answer"]
    ref = [r for r in recs if r["behavior"] == "refuse"]
    mh = [r for r in ans if r["category"] == "multi_hop"]
    sql = [r for r in recs if r["category"] in ("sql", "mixed")]
    walls = [r["wall_ms"] for r in recs if r["status"] != "unavailable"]
    llm = [r["timings_ms"].get("llm_ms", 0.0) for r in recs if r["timings_ms"].get("llm_ms")]
    by_cat: dict[str, Any] = {}
    for cat in sorted({r["category"] for r in recs}):
        rs = [r for r in recs if r["category"] == cat]
        by_cat[cat] = rate([r["correct"] for r in rs])
    by_prov: dict[str, Any] = {}
    for p in sorted({r["provider"] for r in recs}):
        rs = [r for r in recs if r["provider"] == p]
        by_prov[p] = {
            **rate([r["correct"] for r in rs]),
            "outcomes": dict(Counter(r["outcome"] for r in rs)),
            "wall_p50_ms": round(percentile([r["wall_ms"] for r in rs], 50), 0),
        }
    cited = [r for r in ans if "cite_doc_ok" in r]
    sup = [r for r in ans if "cite_support_ok" in r]
    return {
        "cases": len(recs),
        "overall_correct": rate([r["correct"] for r in recs]),
        "answer_correct": rate([r["correct"] for r in ans]),
        "answer_coverage": rate([r["status"] in ANSWERED for r in ans]),
        "conditional_correct": rate([r["correct"] for r in ans if r["status"] in ANSWERED]),
        "multi_hop_correct": rate([r["correct"] for r in mh]),
        "refusal_correct": rate([r["correct"] for r in ref]),
        "false_refusals": rate([r["outcome"] == "wrong_refusal" for r in ans]),
        "sql_mixed_correct": rate([r["correct"] for r in sql]),
        "citation_doc_accuracy": rate([r["cite_doc_ok"] for r in cited]),
        "citation_completeness": rate([r["cite_all"] for r in cited]),
        "citation_support_accuracy": rate([r["cite_support_ok"] for r in sup]),
        "citation_support_completeness": rate([r["cite_support_all"] for r in sup]),
        "quote_verified": {
            "citations_total": sum(r["verification"].get("citations_total", 0) for r in recs),
            "citations_verified": sum(r["verification"].get("citations_verified", 0) for r in recs),
        },
        "unavailable": sum(r["status"] == "unavailable" for r in recs),
        "leaks": sum(bool(r["leaks"]) for r in recs),
        "outcomes": dict(Counter(r["outcome"] for r in recs)),
        "by_category": by_cat,
        "by_provider": by_prov,
        "latency_ms": {
            "wall_p50": round(percentile(walls, 50), 0) if walls else None,
            "wall_p95": round(percentile(walls, 95), 0) if walls else None,
            "llm_p50": round(percentile(llm, 50), 0) if llm else None,
            "llm_p95": round(percentile(llm, 95), 0) if llm else None,
        },
        "latency_by_complexity_ms": {
            kind: {
                "n": len(xs),
                "p50": round(percentile(xs, 50), 0) if xs else None,
                "p95": round(percentile(xs, 95), 0) if xs else None,
            }
            for kind, xs in (
                (
                    "simple",
                    [
                        r["wall_ms"]
                        for r in recs
                        if not _complex(r) and r["status"] != "unavailable"
                    ],
                ),
                (
                    "complex",
                    [r["wall_ms"] for r in recs if _complex(r) and r["status"] != "unavailable"],
                ),
            )
        },
        "tokens": {
            "prompt": sum(r["prompt_tokens"] or 0 for r in recs),
            "completion": sum(r["completion_tokens"] or 0 for r in recs),
        },
        "llm_calls_attempted": sum(r["llm_attempts"] for r in recs),
    }


def _complex(rec: dict[str, Any]) -> bool:
    """Multi-hop / compare / mixed questions (several evidence needs) vs everything else."""
    return rec.get("intent") in ("multi_hop", "compare") or bool(rec.get("mixed"))


def load_checkpoint(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            out[r["id"]] = r
    return out


PROTECTED = frozenset({"CONFIDENTIAL", "RESTRICTED", "UNKNOWN"})


def public_record(rec: dict[str, Any]) -> dict[str, Any]:
    """Committed view (DATA_GOVERNANCE: committed experiment files carry no protected answer
    text): never the raw model output; for answers built from CONFIDENTIAL / RESTRICTED /
    UNKNOWN evidence or from SQL results, the answer text and quotes are replaced by a marker.
    Scores, statuses, providers and document ids are kept. Full text stays in var/ (ignored)."""
    out = {k: v for k, v in rec.items() if k != "model_output"}
    protected = rec.get("egress_class") in PROTECTED or rec.get("sql_citations")
    if protected and rec.get("answer"):
        out["answer"] = "[redacted: protected source - see var/eval_p7]"
        out["citations"] = [{**c, "quote": "[redacted]"} for c in rec.get("citations", [])]
    return out
