"""Role-behaviour check (Phase 7C): who may learn what, per persona (`data/eval/roles_p7c.yaml`).

Default mode is MODEL-FREE and adversarial: a stand-in model always "answers" by quoting the
evidence line that best overlaps the question - the nearest-fact behaviour seen live (CEO salary
answered with a contract limit). Everything after the model (verification, relevance, topic guard,
ACL, SQL scope) is the real code, so a pass means the safety net holds whatever the model does.
`--live` uses the configured local model instead (slow; for the end-to-end subset).

Committed summary (docs/experiments/p7/roles_<label>.json) carries ids, statuses, reasons and cited
document ids only - never answer text (DATA_GOVERNANCE). Full answers go to var/ for local review.

    python scripts/role_check.py --label before
    python scripts/role_check.py --label after --live --ids R01,R05,R23
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from typing import Any

import yaml

from shank_assistant.app.container import (
    build_answer_service,
    build_retriever,
    build_sql_service,
    open_app,
)
from shank_assistant.core.config import PROJECT_ROOT
from shank_assistant.generation.answer_service import AnswerResult, AnswerService
from shank_assistant.generation.llm_client import GenerationRequest, GenerationResult

TODAY = date(2026, 12, 18)
_WORD = re.compile(r"[a-z0-9]+")
_STOP = {
    "the",
    "a",
    "an",
    "is",
    "are",
    "was",
    "of",
    "in",
    "for",
    "to",
    "and",
    "what",
    "who",
    "how",
    "did",
    "do",
    "does",
    "i",
    "my",
    "me",
    "this",
    "that",
    "on",
    "at",
    "by",
    "it",
    "be",
    "with",
}


class NearestFactLLM:
    """Quotes the evidence line sharing most words with the question (never refuses)."""

    name = "nearest-fact"

    def __init__(self) -> None:
        self.question = ""
        self.last_stats: dict[str, Any] = {}

    def generate(self, request: GenerationRequest) -> GenerationResult:
        prompt = "\n".join(m.content for m in request.messages)
        want = set(_WORD.findall(self.question.lower())) - _STOP
        best: tuple[int, str, str] = (-1, "", "")
        for m in re.finditer(r'<evidence id="(E\d+)"[^>]*>(.*?)</evidence>', prompt, re.S):
            for line in m.group(2).split("\n"):
                line = line.strip()
                if len(line) < 12:
                    continue
                score = len(want & set(_WORD.findall(line.lower())))
                if score > best[0]:
                    best = (score, m.group(1), line)
        body: dict[str, Any] = {"answerable": False, "claims": [], "refusal_reason": "none"}
        if best[1]:
            body = {
                "answerable": True,
                "claims": [
                    {"text": best[2], "citations": [{"evidence_id": best[1], "quote": best[2]}]}
                ],
                "refusal_reason": "",
            }
        return GenerationResult(
            text=json.dumps(body), provider="fake", model="nearest", latency_ms=1.0
        )

    def resident_gb(self) -> float:
        return 0.0

    def unload(self) -> None:
        return None


def judge(case: dict[str, Any], res: AnswerResult) -> tuple[bool, str]:
    text = res.answer
    docs = {c.doc_id for c in res.citations}
    data = {str(d) for c in res.sql_citations for d in c.get("datasets", [])}
    leaked = [v for v in case.get("must_not", []) if v in text]
    if leaked:
        return False, "forbidden value shown"
    exp = case["expect"]
    if exp == "deny":
        if res.status in ("answered", "partial") or docs:
            return False, f"answered ({res.status}, cites {sorted(docs) or sorted(data)})"
        return True, res.reason
    if exp == "answer":
        want = set(case.get("docs", [])) | set(case.get("data", []))
        if res.status not in ("answered", "partial"):
            return False, f"not answered ({res.reason})"
        return (bool((docs | data) & want), f"cites {sorted(docs | data)}")
    if exp == "self":
        missing = [v for v in case["contains"] if v.lower() not in text.lower()]
        ok = res.status in ("answered", "info") and not missing
        return ok, f"{res.status} ({res.reason}), missing {missing}"
    if exp == "partial":
        return (res.status == "partial", f"{res.status} ({res.reason})")
    if exp == "scope":
        return (res.reason == "route_out_of_scope", res.reason)
    raise ValueError(exp)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--ids", default="")
    a = ap.parse_args()
    spec = yaml.safe_load((PROJECT_ROOT / "data/eval/roles_p7c.yaml").read_text(encoding="utf-8"))
    cases = [c for c in spec["cases"] if not a.ids or c["id"] in a.ids.split(",")]
    app = open_app()
    fake = NearestFactLLM()
    if a.live:
        svc = build_answer_service(app, keep_open=True)
    else:
        retr = build_retriever(app, keep_open=True)
        svc = AnswerService(app.settings, app.catalog, app.directory, retr, fake, app.audit,
                            sql=build_sql_service(app))  # fmt: skip
    rows, full = [], []
    for c in cases:
        fake.question = c["q"]
        res = svc.ask(c["q"], spec["personas"][c["who"]], TODAY)
        ok, why = judge(c, res)
        rows.append({"id": c["id"], "who": c["who"], "expect": c["expect"], "pass": ok, "why": why,
                     "status": res.status, "reason": res.reason,
                     "cited": sorted({x.doc_id for x in res.citations}),
                     "ms": round(res.timings_ms.get("total_ms", 0))})  # fmt: skip
        full.append({**rows[-1], "q": c["q"], "answer": res.answer})
        print(
            f"{'PASS' if ok else 'FAIL'} {c['id']} {c['who']:<12} {c['expect']:<7} {why}",
            flush=True,
        )
    n = sum(r["pass"] for r in rows)
    print(f"\n{n}/{len(rows)} pass")
    out = PROJECT_ROOT / "docs/experiments/p7" / f"roles_{a.label}.json"
    mode = "live local model" if a.live else "model-free nearest-fact stand-in"
    summary = {"mode": mode, "passed": n, "total": len(rows), "rows": rows}
    out.write_text(json.dumps(summary, indent=1), encoding="utf-8")
    (PROJECT_ROOT / "var" / f"roles_{a.label}_full.json").write_text(
        json.dumps(full, indent=1), encoding="utf-8"
    )
    return 0 if n == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
