"""Experiment runner: per-case checkpoint and resume (exp_016 lost 60 answered cases to a crash)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from shank_assistant.core.config import PROJECT_ROOT
from shank_assistant.evaluation.golden import GoldenSet, load_golden
from shank_assistant.evaluation.runner import ExperimentConfig, run_experiment


def _cfg() -> ExperimentConfig:
    return ExperimentConfig("exp_t", "checkpoint test", "p1", "retrieval", 5, "0", {})


def _two_cases() -> GoldenSet:
    gs = load_golden(PROJECT_ROOT / "data" / "eval" / "seed_questions_p1.yaml")
    return GoldenSet(gs.as_of_default, gs.cases[:2])


def test_records_checkpointed_then_resumed_without_reasking(ingested: Any, tmp_path: Path) -> None:
    out, docs = tmp_path / "rec", tmp_path / "docs"
    gs = _two_cases()
    run_experiment(ingested, gs, _cfg(), out, docs, name="v")
    final = out / "records_v_retrieval.jsonl"
    first = [json.loads(x) for x in final.read_text(encoding="utf-8").splitlines()]
    assert [r["id"] for r in first] == [c.id for c in gs.cases]
    assert not (out / "records_v_retrieval.partial.jsonl").exists()  # removed when complete

    # Simulate an interruption after case 1: only its record is in the checkpoint file.
    marked = {**first[0], "from_checkpoint": True}
    (out / "records_v_retrieval.partial.jsonl").write_text(json.dumps(marked) + "\n", "utf-8")
    summary = run_experiment(ingested, gs, _cfg(), out, docs, name="v", resume=True)
    again = [json.loads(x) for x in final.read_text(encoding="utf-8").splitlines()]
    assert again[0].get("from_checkpoint") is True  # reused, not re-asked
    assert "from_checkpoint" not in again[1] and again[1]["id"] == gs.cases[1].id
    assert summary["run"]["resumed_cases"] == 1


def test_fresh_run_discards_stale_checkpoint(ingested: Any, tmp_path: Path) -> None:
    out, docs = tmp_path / "rec", tmp_path / "docs"
    out.mkdir()
    stale = {"id": _two_cases().cases[0].id, "stale": True}
    (out / "records_v_retrieval.partial.jsonl").write_text(json.dumps(stale) + "\n", "utf-8")
    summary = run_experiment(ingested, _two_cases(), _cfg(), out, docs, name="v")
    recs = (out / "records_v_retrieval.jsonl").read_text(encoding="utf-8")
    assert '"stale"' not in recs and summary["run"]["resumed_cases"] == 0
