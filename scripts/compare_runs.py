"""Paired comparison of variant runs against a baseline run (per-case records).

Usage: python scripts/compare_runs.py BASELINE.jsonl CANDIDATE.jsonl [CANDIDATE ...]
           [--out docs/experiments/comparisons.json]
Records live in var/experiments/<exp_id>/records_<variant>_retrieval.jsonl.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from shank_assistant.evaluation.compare import load_records, paired


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("baseline")
    ap.add_argument("candidates", nargs="+")
    ap.add_argument("--out")
    ns = ap.parse_args()
    base = load_records(Path(ns.baseline))
    rows = []
    for c in ns.candidates:
        cand = load_records(Path(c))
        for metric in ("rr", "recall@5", "hit@1"):
            r = {
                "baseline": Path(ns.baseline).stem,
                "candidate": Path(c).stem,
                **paired(base, cand, metric),
            }
            rows.append(r)
            print(
                f"{r['candidate']:<45} {metric:<9} diff {r['mean_diff']:+.4f} "
                f"CI95 [{r['ci95'][0]:+.3f}, {r['ci95'][1]:+.3f}] "
                f"W/T/L {r['wins']}/{r['ties']}/{r['losses']}{'  *' if r['significant'] else ''}"
            )
    if ns.out:
        Path(ns.out).write_text(json.dumps(rows, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
