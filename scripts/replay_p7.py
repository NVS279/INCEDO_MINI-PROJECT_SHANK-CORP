"""Re-verify saved Phase 7 eval records with the CURRENT verifier (no model calls).

Usage: python scripts/replay_p7.py RUN [RUN ...] [--threshold 0.8] [--no-nli] [--tag NAME]
Reads var/eval_p7/<RUN>.jsonl, writes docs/experiments/p7/<RUN>__replay[_TAG].json.
Records that cannot be replayed (mixed SQL answers, no model output) are kept as recorded.
"""

from __future__ import annotations

import argparse
import json
from datetime import date

from shank_assistant.app.container import open_app
from shank_assistant.core.config import PROJECT_ROOT
from shank_assistant.evaluation.golden import load_golden
from shank_assistant.evaluation.p7_eval import load_checkpoint, public_record, summarize
from shank_assistant.evaluation.replay import replay
from shank_assistant.generation.nli import NliModel


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--threshold", type=float, default=None)
    ap.add_argument("--no-nli", action="store_true")
    ap.add_argument("--tag", default="")
    ap.add_argument("--dataset", default="golden_p5_v1_2.yaml", help="data/eval file of the runs")
    ns = ap.parse_args()
    app = open_app()
    s = app.settings
    v = s.verification
    nli = None if ns.no_nli else NliModel(
        v.model_dir(s.data_path / s.reranking.cache_dir), v.nli_file, v.nli_max_tokens)  # fmt: skip
    thr = ns.threshold if ns.threshold is not None else v.contradiction_threshold
    gs = load_golden(PROJECT_ROOT / "data" / "eval" / ns.dataset)
    cases = {c.id: c for c in gs.cases}
    today = date.fromisoformat(gs.as_of_default)
    for run in ns.runs:
        recs = []
        for rid, rec in load_checkpoint(s.data_path / "eval_p7" / f"{run}.jsonl").items():
            new = replay(app, cases[rid], rec, nli, s.generation.min_answer_relevance, today, thr)
            recs.append(new if new is not None else {**rec, "replayed": False})
        summ = summarize(recs)
        name = f"{run}__replay{'_' + ns.tag if ns.tag else ''}"
        out = PROJECT_ROOT / "docs" / "experiments" / "p7" / f"{name}.json"
        out.write_text(json.dumps({"meta": {"source_run": run, "threshold": thr,
                                            "nli": not ns.no_nli},
                                   "summary": summ,
                                   "records": [public_record(r) for r in recs]},
                                  indent=1, default=str), encoding="utf-8")  # fmt: skip
        ac = summ["answer_correct"]
        print(f"{run}: overall {summ['overall_correct']['k']}/{summ['overall_correct']['n']} "
              f"answer {ac['k']}/{ac['n']} outcomes {summ['outcomes']}")  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
