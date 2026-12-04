"""Run an experiment config: validate the seed set, then retrieval-only or full evaluation.

Usage: python scripts/run_experiment.py configs/experiments/exp_001.yaml [--mode retrieval|full]
Full mode needs a running local Ollama and takes several minutes (sequential, one model).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

from shank_assistant.app.container import open_app
from shank_assistant.core.config import PROJECT_ROOT, load_settings
from shank_assistant.evaluation.golden import load_golden, validate
from shank_assistant.evaluation.runner import ExperimentConfig, run_experiment


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--mode", choices=["retrieval", "full"], default="retrieval")
    ns = ap.parse_args()
    raw = yaml.safe_load(Path(ns.config).read_text(encoding="utf-8"))
    cfg = ExperimentConfig(
        raw["id"],
        raw["description"],
        raw["dataset"],
        ns.mode,
        int(raw.get("k", 5)),
        str(raw.get("keep_alive", "5m")),
        dict(raw.get("overrides") or {}),
    )
    app = open_app(load_settings(overrides=cfg.overrides or None))
    try:
        gs = load_golden(PROJECT_ROOT / cfg.dataset)
        errors = validate(gs, app.catalog, app.directory)
        if errors:
            print("Seed set INVALID:\n  " + "\n  ".join(errors))
            return 1
        print(f"seed set valid: {len(gs.cases)} cases")
        summary = run_experiment(
            app,
            gs,
            cfg,
            app.settings.data_path / "experiments" / cfg.id,
            PROJECT_ROOT / "docs" / "experiments",
        )
        print(json.dumps(summary, indent=1))
        return 0
    finally:
        app.close()


if __name__ == "__main__":
    raise SystemExit(main())
