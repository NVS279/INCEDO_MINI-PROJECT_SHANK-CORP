"""Score the NL->SQL route on the frozen Phase 5 golden set (deterministic, no LLM).

Usage: python scripts/eval_sql.py --split dev [--split test --split confirm]
Writes var/eval/sql_<splits>_<timestamp>.json and prints the summary. Run held-out splits only
after dev-driven changes are finished (they are reported, never tuned on).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime

import yaml

from shank_assistant.app.container import build_sql_service, open_app
from shank_assistant.core.config import PROJECT_ROOT
from shank_assistant.evaluation.golden import load_golden
from shank_assistant.evaluation.golden_p5 import verify_frozen
from shank_assistant.evaluation.sql_eval import evaluate_sql

EVAL = PROJECT_ROOT / "data" / "eval"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", action="append", required=True, choices=["dev", "test", "confirm"])
    ns = ap.parse_args()
    errs = verify_frozen(EVAL / "golden_p5.yaml", EVAL / "golden_p5.lock.json")
    if errs:
        print("\n".join(errs))
        return 1
    gs = load_golden(EVAL / "golden_p5.yaml")
    app = open_app()
    service = build_sql_service(app)
    if service is None:
        print("SQL route disabled or business DB missing (python scripts/tasks.py business-db)")
        return 1
    cases = [c for c in gs.cases if c.split in ns.split]
    sql_exp = yaml.safe_load((EVAL / "sql_expectations_p5.yaml").read_text(encoding="utf-8"))
    report = evaluate_sql(cases, service, app.directory, sql_exp["cases"])
    out = PROJECT_ROOT / "var" / "eval"
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().astimezone().strftime("%Y%m%dT%H%M%S")
    path = out / f"sql_{'-'.join(ns.split)}_{stamp}.json"
    path.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "results"}, indent=1))
    for r in report["results"]:
        if not r["passed"]:
            print(
                f"FAIL {r['id']} expected={r['expected_status']} got={r['status']}/{r['reason']}"
                f" leaked={r['leaked']} failures={r['failures']} :: {r['text'][:120]!r}"
            )
    print(f"report: {path.relative_to(PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
