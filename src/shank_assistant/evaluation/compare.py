"""Paired comparison of two retrieval runs on the SAME cases (Phase 2 selection evidence).

A mean difference of 0.01 MRR on 58 ranked cases is one question moving one rank: noise. So a
candidate replaces the baseline only if the paired bootstrap 95 % interval of the per-case
difference excludes 0 (or, for ties, it is cheaper). Deterministic: fixed seed, pure Python.
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any


def load_records(path: Path) -> dict[str, dict[str, Any]]:
    """Ranked cases (with gold) of one run, keyed by case id."""
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r.get("gold_refs"):
            out[r["id"]] = r
    return out


def paired(
    a: dict[str, dict[str, Any]],
    b: dict[str, dict[str, Any]],
    metric: str = "rr",
    n_boot: int = 10_000,
    seed: int = 20260401,
) -> dict[str, Any]:
    """Difference b - a on the common cases: mean, win/tie/loss and a 95 % bootstrap CI."""
    ids = sorted(set(a) & set(b))
    if not ids:
        raise ValueError("no common ranked cases")
    d = [float(b[i][metric]) - float(a[i][metric]) for i in ids]
    rng = random.Random(seed)  # noqa: S311 - resampling, not security
    n = len(d)
    boots = sorted(sum(d[rng.randrange(n)] for _ in range(n)) / n for _ in range(n_boot))
    lo, hi = boots[int(0.025 * n_boot)], boots[int(0.975 * n_boot) - 1]
    return {
        "metric": metric,
        "cases": n,
        "mean_diff": round(sum(d) / n, 4),
        "ci95": [round(lo, 4), round(hi, 4)],
        "wins": sum(x > 0 for x in d),
        "ties": sum(x == 0 for x in d),
        "losses": sum(x < 0 for x in d),
        "significant": lo > 0 or hi < 0,
    }
