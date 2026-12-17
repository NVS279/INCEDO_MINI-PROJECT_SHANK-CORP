"""The frozen Phase 5 primary set: unchanged since freezing, 200 cases in the planned
category x split cells, reused cases dev-only, and no evidence family spanning splits."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace

from shank_assistant.core.config import PROJECT_ROOT
from shank_assistant.evaluation.golden import load_golden, split_integrity
from shank_assistant.evaluation.golden_p5 import PLAN, verify_frozen

EVAL = PROJECT_ROOT / "data" / "eval"


def test_frozen_set_matches_lock() -> None:
    assert verify_frozen(EVAL / "golden_p5.yaml", EVAL / "golden_p5.lock.json") == []


def test_split_integrity_and_plan() -> None:
    gs = load_golden(EVAL / "golden_p5.yaml")
    assert len(gs.cases) == 200
    assert split_integrity(gs, PLAN) == []
    assert Counter(c.split for c in gs.cases) == {"dev": 120, "test": 60, "confirm": 20}


def test_reused_cases_are_dev_only_and_traceable() -> None:
    gs = load_golden(EVAL / "golden_p5.yaml")
    reused = [c for c in gs.cases if c.provenance == "reused"]
    assert reused and all(c.split == "dev" and c.reuse_of for c in reused)
    assert len({c.reuse_of for c in reused}) == len(reused)


def test_family_leak_is_detected() -> None:
    gs = load_golden(EVAL / "golden_p5.yaml")
    dev = next(c for c in gs.cases if c.split == "dev")
    i = next(i for i, c in enumerate(gs.cases) if c.split == "test")
    gs.cases[i] = replace(gs.cases[i], family=dev.family)  # held-out case reusing dev evidence
    assert any("spans splits" in e for e in split_integrity(gs, PLAN))
