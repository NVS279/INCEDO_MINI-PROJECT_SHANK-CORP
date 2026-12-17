"""Run an experiment config: validate the dev set, then retrieval-only or full evaluation.

Usage:
  python scripts/run_experiment.py configs/experiments/exp_001.yaml [--mode retrieval|full]
      single-config experiment on the production index (Phase 1 style)
  python scripts/run_experiment.py configs/experiments/exp_003.yaml [--only a,b] [--sample N]
      staged experiment: every variant in its own subprocess on an isolated workspace, then a
      generated results table + docs/experiments/LEADERBOARD.md
  python scripts/run_experiment.py CONFIG --variant NAME   (one variant, in-process)
  python scripts/run_experiment.py CONFIG --report-only    (re-generate tables + report)
  python scripts/run_experiment.py CONFIG --variant NAME --ids P3-066,P3-067
      re-run named cases of one variant (e.g. lost to an infrastructure fault) into a separate
      records_<variant>_ids_<mode>.jsonl; the original records are never overwritten
Full mode needs a running local Ollama and takes several minutes (sequential, one model).
"""

from __future__ import annotations

import argparse
import json
import traceback
from pathlib import Path

from shank_assistant.app.container import open_app
from shank_assistant.core.config import PROJECT_ROOT, load_settings
from shank_assistant.core.errors import ValidationFailed
from shank_assistant.evaluation.experiments import (
    aggregate,
    load_experiment,
    record_failure,
    run_all,
    variant_settings,
    write_leaderboard,
)
from shank_assistant.evaluation.golden import GoldenSet, load_golden, validate
from shank_assistant.evaluation.runner import ExperimentConfig, run_experiment
from shank_assistant.evaluation.workspace import open_workspace


def _sample(gs: GoldenSet, n: int | None) -> GoldenSet:
    """Evenly spaced screening subset (deterministic)."""
    if not n or n >= len(gs.cases):
        return gs
    step = len(gs.cases) / n
    return GoldenSet(gs.as_of_default, [gs.cases[int(i * step)] for i in range(n)])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--mode", choices=["retrieval", "full"], default="retrieval")
    ap.add_argument("--variant", help="run one variant in this process")
    ap.add_argument("--only", default="", help="comma-separated variants (staged experiments)")
    ap.add_argument("--sample", type=int, default=None, help="screening: N evenly spaced cases")
    ap.add_argument(
        "--resume", action="store_true", help="reuse cases checkpointed by an interrupted run"
    )
    ap.add_argument("--ids", default="", help="with --variant: re-run only these case IDs")
    ap.add_argument("--rebuild", action="store_true", help="rebuild the variant workspace")
    ap.add_argument("--report-only", action="store_true", help="regenerate tables/reports only")
    ns = ap.parse_args()
    raw = load_experiment(Path(ns.config))
    if ns.report_only:
        aggregate(raw, ns.mode, ns.sample)
        write_leaderboard()
        return 0
    if raw.get("variants") and not ns.variant:
        only = [x for x in ns.only.split(",") if x] or None
        return run_all(Path(ns.config), ns.mode, ns.sample, only, ns.rebuild, ns.resume)
    datasets = raw["dataset"] if isinstance(raw["dataset"], list) else [raw["dataset"]]
    cfg = ExperimentConfig(
        raw["id"],
        raw["description"],
        ",".join(datasets),
        ns.mode,
        int(raw.get("k", 5)),
        str(raw.get("keep_alive", "5m")),
        dict(raw.get("overrides") or {}),
    )
    if ns.variant is None:  # single config on the production index (exp_001 style)
        app = open_app(load_settings(overrides=cfg.overrides or None))
        target, name, manifest = app, None, None
    else:
        app = open_app()  # production: read-only source of published documents
        try:
            ws = open_workspace(app, variant_settings(raw, ns.variant), rebuild=ns.rebuild)
        except ValidationFailed as exc:  # e.g. chunk longer than the model limit
            record_failure(raw["id"], ns.variant, ns.mode, ns.sample, "infeasible", str(exc))
            print("INFEASIBLE:", exc)
            app.close()
            return 2
        except Exception as exc:
            record_failure(raw["id"], ns.variant, ns.mode, ns.sample, "failed", repr(exc))
            traceback.print_exc()
            app.close()
            return 1
        target, name, manifest = ws.app, ns.variant, ws.manifest
    try:
        gs = load_golden([PROJECT_ROOT / d for d in datasets])
        if raw.get("splits"):  # Phase 5 primary set: score only the named splits
            gs = GoldenSet(gs.as_of_default, [c for c in gs.cases if c.split in raw["splits"]])
        gs = _sample(gs, ns.sample)
        ids = [x.strip() for x in ns.ids.split(",") if x.strip()]
        if ids:
            if name is None or ns.sample:
                print("--ids needs --variant and no --sample")
                return 2
            missing = set(ids) - {c.id for c in gs.cases}
            if missing:
                print("unknown case IDs:", sorted(missing))
                return 2
            gs = GoldenSet(gs.as_of_default, [c for c in gs.cases if c.id in ids])
        errors = validate(gs, app.catalog, app.directory)  # labels checked on production
        if errors:
            print("Dev set INVALID:\n  " + "\n  ".join(errors))
            return 1
        print(f"dev set valid: {len(gs.cases)} cases")
        stem = None if name is None else name + (f"_s{ns.sample}" if ns.sample else "")
        if stem is not None and ids:
            stem += "_ids"  # separate file: a re-run never overwrites the original records
        summary = run_experiment(
            target,
            gs,
            cfg,
            app.settings.data_path / "experiments" / cfg.id,
            PROJECT_ROOT / "docs" / "experiments" / (cfg.id if name else ""),
            name=stem,
            workspace=manifest,
            resume=ns.resume,
        )
        print(json.dumps(summary["retrieval"], indent=1))
        return 0
    finally:
        if target is not app:
            target.close()
        app.close()


if __name__ == "__main__":
    raise SystemExit(main())
