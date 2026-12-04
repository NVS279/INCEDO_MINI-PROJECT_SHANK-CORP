"""Paired bootstrap: identical runs are not significant; a consistent gain is."""

from __future__ import annotations

from typing import Any

from shank_assistant.evaluation.compare import paired


def _run(vals: list[float]) -> dict[str, dict[str, Any]]:
    return {f"c{i}": {"rr": v} for i, v in enumerate(vals)}


def test_identical_runs_not_significant() -> None:
    r = paired(_run([0.5, 1.0, 0.2] * 10), _run([0.5, 1.0, 0.2] * 10), n_boot=500)
    assert r["mean_diff"] == 0 and r["ties"] == 30 and not r["significant"]


def test_one_case_change_is_noise_consistent_gain_is_not() -> None:
    base = [0.5] * 40
    one = [1.0] + [0.5] * 39
    assert not paired(_run(base), _run(one), n_boot=2000)["significant"]
    assert paired(_run(base), _run([1.0] * 40), n_boot=500)["significant"]
