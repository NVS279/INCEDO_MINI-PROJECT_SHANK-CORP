"""Stage-by-stage retrieval diagnosis on the production config (no LLM).

Usage:
  python scripts/diagnose_retrieval.py --set historical   # the 145 exposed cases, original labels
  python scripts/diagnose_retrieval.py --set dev          # golden_p5 dev split (errata view)
Writes docs/experiments/p5_hardening/diagnosis_<set>.json. Never run on held-out splits:
diagnosis drives configuration choices.
"""

from __future__ import annotations

import argparse
import json
import sys

from shank_assistant.app.container import build_retriever, open_app
from shank_assistant.core.config import PROJECT_ROOT
from shank_assistant.evaluation.golden import load_golden
from shank_assistant.evaluation.stage_diagnosis import run

EVAL = PROJECT_ROOT / "data" / "eval"
SETS = {
    "historical": [
        EVAL / "seed_questions_p1.yaml",
        EVAL / "dev_p2.yaml",
        EVAL / "dev_p3.yaml",
        EVAL / "dev_p3_multihop.yaml",
    ],
    "revalidated": [EVAL / "regression_145_revalidated.yaml"],
    "dev": [EVAL / "golden_p5_v1_2.yaml"],
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", required=True, choices=sorted(SETS))
    ns = ap.parse_args()
    gs = load_golden(SETS[ns.set])
    cases = [c for c in gs.cases if ns.set != "dev" or c.split == "dev"]
    app = open_app()
    retriever = build_retriever(app, keep_open=True)
    try:
        report = run(app, retriever, cases, gs.as_of_default)
    finally:
        retriever.close()
    out = PROJECT_ROOT / "docs" / "experiments" / "p5_hardening" / f"diagnosis_{ns.set}.json"
    out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report["summary"], indent=1))
    print(f"report: {out.relative_to(PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
