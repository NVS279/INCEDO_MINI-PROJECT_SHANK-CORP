"""Assemble, validate and freeze the Phase 5 primary evaluation set (200 cases).

Usage:
  python scripts/build_golden_p5.py            # assemble + validate + split integrity (no write)
  python scripts/build_golden_p5.py --freeze   # ...and write data/eval/golden_p5.yaml + lock
  python scripts/build_golden_p5.py --verify   # check the frozen file against its lock
  python scripts/build_golden_p5.py --calibration  # write the Phase 7 judge-calibration pack
  python scripts/build_golden_p5.py --revalidated  # 145 exposed cases with current labels

Validation runs against the published catalog (gold snippets, persona readability), so the API
need not be running but the index must be built. See evaluation/golden_p5.py for the rules.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from collections import Counter
from pathlib import Path

import yaml

from shank_assistant.app.container import open_app
from shank_assistant.core.config import PROJECT_ROOT
from shank_assistant.evaluation.golden import load_golden, split_integrity, validate
from shank_assistant.evaluation.golden_p5 import (
    PLAN,
    assemble,
    calibration_pack,
    revalidated_regression,
    verify_frozen,
    write_frozen,
)

EVAL = PROJECT_ROOT / "data" / "eval"
OUT = EVAL / "golden_p5.yaml"
LOCK = EVAL / "golden_p5.lock.json"
HEADER = """# FROZEN Phase 5 primary set (200 cases), built by scripts/build_golden_p5.py.
# Do not edit by hand: change golden_p5_new.yaml / revalidation_p5.yaml, rebuild and record why.
# dev = tuning; test = held-out (report only); confirm = final confirmation (touch once).
# Reused (previously exposed) cases are dev-only (provenance: reused, reuse_of: original id).
# verification_status assistant_validated = structural + chunk-text review by the assistant, NOT
# human approval. Families never span splits (golden.split_integrity).
# Freeze v1.1: three label errata before any held-out run (listed in golden_p5_new.yaml).
"""

REVAL_HEADER = """# GENERATED (build_golden_p5.py --revalidated): the 145 exposed cases with
# the recorded Phase 5 label changes (revalidation_p5.yaml) applied = current-corpus truth.
# The original files keep the historical labels (comparability with Phase 3/4). Do not edit.
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--freeze", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--calibration", action="store_true")
    ap.add_argument("--revalidated", action="store_true")
    ns = ap.parse_args()
    if ns.revalidated:
        path = EVAL / "regression_145_revalidated.yaml"
        body = yaml.safe_dump(
            {"as_of_default": "2026-12-01", "version": 1, "cases": revalidated_regression(EVAL)},
            sort_keys=False,
            width=120,
        )
        path.write_text(REVAL_HEADER + body, encoding="utf-8", newline="\n")
        print(f"{path.name}: 145 exposed cases with revalidation_p5.yaml applied")
        return 0
    if ns.calibration:
        pack = calibration_pack(OUT)
        path = EVAL / "judge_calibration_p7.yaml"
        path.write_text(yaml.safe_dump(pack, sort_keys=False, width=120), encoding="utf-8")
        print(f"{len(pack['cases'])} calibration cases -> {path.name} (pending human review)")
        return 0
    if ns.verify:
        errs = verify_frozen(OUT, LOCK)
        print("\n".join(errs) or "frozen set matches lock")
        return 1 if errs else 0
    asm = assemble(EVAL, PROJECT_ROOT / "data" / "metadata.csv")
    with tempfile.TemporaryDirectory() as tmp:
        probe = Path(tmp) / "golden_p5.yaml"
        write_frozen(asm, probe, Path(tmp) / "lock.json", HEADER)
        gs = load_golden(probe)
    app = open_app()
    errs = asm.errors + validate(gs, app.catalog, app.directory) + split_integrity(gs, PLAN)
    counts = Counter((c.split, c.provenance) for c in gs.cases)
    print(
        f"cases={len(gs.cases)} " + " ".join(f"{s}/{p}={n}" for (s, p), n in sorted(counts.items()))
    )
    if errs:
        print(f"{len(errs)} error(s):")
        print("\n".join(f"  {e}" for e in errs))
        return 1
    print("validation + split integrity: OK")
    if ns.freeze:
        lock = write_frozen(asm, OUT, LOCK, HEADER)
        print(f"frozen {OUT.name} sha256={lock['sha256'][:16]} splits={lock['splits']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
