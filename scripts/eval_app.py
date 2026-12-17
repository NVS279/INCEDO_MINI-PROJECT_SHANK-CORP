"""Application-level evaluation of document / SQL / mixed routing (P5 corrective pass).

Usage:
  python scripts/eval_app.py                      # deterministic: no LLM calls (NoModelLLM)
  python scripts/eval_app.py --real-model --ids G5-D028,G5-D029   # needs Ollama running
Dev golden SQL + mixed cases and the frozen routing variations only (never held-out).
Writes docs/experiments/p5_hardening/app_eval[_real].json.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict

from shank_assistant.app.container import (
    build_answer_service,
    build_retriever,
    build_sql_service,
    open_app,
)
from shank_assistant.core.config import PROJECT_ROOT
from shank_assistant.evaluation.app_eval import (
    NoModelLLM,
    RecordingSql,
    evaluate,
    load_cases,
    summarize,
)
from shank_assistant.generation.answer_service import AnswerService


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--real-model", action="store_true")
    ap.add_argument("--ids", default="", help="comma-separated case ids (default: all)")
    ns = ap.parse_args()
    app = open_app()
    cases = load_cases(PROJECT_ROOT / "data" / "eval")
    if ns.ids:
        keep = set(ns.ids.split(","))
        cases = [c for c in cases if c.id in keep]
    if ns.real_model:
        svc = build_answer_service(app)
        llm: object = svc.llm
    else:
        llm = NoModelLLM()
        svc = AnswerService(app.settings, app.catalog, app.directory, build_retriever(app),
                            llm, app.audit, sql=None)  # type: ignore[arg-type]  # fmt: skip

    inner = build_sql_service(app)
    assert inner is not None, "SQL route disabled"
    rec = RecordingSql(inner)
    svc.sql = rec  # type: ignore[assignment]
    recs = evaluate(svc, rec, cases, app.directory, app.catalog, app.settings.sql.display_rows)
    summary = summarize(recs, getattr(llm, "calls", -1), ns.real_model)
    out = PROJECT_ROOT / "docs" / "experiments" / "p5_hardening"
    name = "app_eval_real.json" if ns.real_model else "app_eval.json"
    (out / name).write_text(
        json.dumps({"summary": summary, "records": [asdict(r) for r in recs]}, indent=1),
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
