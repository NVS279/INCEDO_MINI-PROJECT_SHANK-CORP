"""Rank fusion for hybrid retrieval (pure functions, unit-tested).

Reciprocal Rank Fusion (Cormack et al., 2009): score(d) = sum_i w_i / (k + rank_i(d)).
It uses ranks only, so BM25 scores (unbounded) and cosine similarities (-1..1) never need to be
put on one scale; k (default 60) damps the influence of the very top ranks.

Weighted fusion: min-max normalise each branch's scores to [0, 1] inside the candidate pool and
take w * dense + (1 - w) * sparse; a candidate missing from a branch gets 0 for it. It can exploit
score gaps RRF ignores, but is sensitive to outliers and to the pool size, so it is measured
against RRF (exp_010) rather than assumed better.
"""

from __future__ import annotations

from collections.abc import Sequence


def rrf(
    rankings: Sequence[Sequence[str]], k: int = 60, weights: Sequence[float] | None = None
) -> dict[str, float]:
    if k <= 0:
        raise ValueError("rrf k must be positive")
    ws = list(weights) if weights is not None else [1.0] * len(rankings)
    if len(ws) != len(rankings):
        raise ValueError("one weight per ranking")
    out: dict[str, float] = {}
    for w, ranking in zip(ws, rankings, strict=True):
        for rank, item in enumerate(ranking, start=1):
            out[item] = out.get(item, 0.0) + w / (k + rank)
    return out


def minmax(scores: dict[str, float]) -> dict[str, float]:
    if not scores:
        return {}
    lo, hi = min(scores.values()), max(scores.values())
    if hi - lo < 1e-12:
        return {key: 1.0 for key in scores}
    return {key: (v - lo) / (hi - lo) for key, v in scores.items()}


def weighted(
    dense: dict[str, float], sparse: dict[str, float], dense_weight: float
) -> dict[str, float]:
    if not 0.0 <= dense_weight <= 1.0:
        raise ValueError("dense_weight must be in [0, 1]")
    nd, ns = minmax(dense), minmax(sparse)
    return {
        key: dense_weight * nd.get(key, 0.0) + (1.0 - dense_weight) * ns.get(key, 0.0)
        for key in set(nd) | set(ns)
    }


def ordered(scores: dict[str, float]) -> list[str]:
    """Highest score first; ties broken by id so results are deterministic."""
    return [k for k, _ in sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))]
