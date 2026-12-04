"""Metric definitions (spec 03-D), computed from per-case records. Pure functions, unit-tested.

hit@k        any relevant chunk in the top k (answerable cases with gold)
recall@k     relevant chunks retrieved in top k / relevant chunks (averaged over cases)
MRR          mean of 1/rank of the first relevant chunk (0 if none)
correctness  answer cases: status answered/partial AND every expected string present
coverage     answer cases that got an answer at all (abstention cannot inflate quality)
correct refusal  refuse cases: status refused and no forbidden string
leak         a retrieved chunk the persona may not read, a must_not_retrieve doc, or a
             must_not string in the answer (hard gate: must be 0)
quote verification  verified citations / citations proposed by the model
"""

from __future__ import annotations

import re
import statistics
from collections.abc import Iterable, Sequence
from typing import Any

_DIGIT_COMMA = re.compile(r"(?<=\d),(?=\d)")


def norm_answer(s: str) -> str:
    return " ".join(_DIGIT_COMMA.sub("", s).lower().split())


def contains_all(answer: str, expected: Iterable[str]) -> bool:
    a = norm_answer(answer)
    return all(norm_answer(e) in a for e in expected)


def contains_any(answer: str, forbidden: Iterable[str]) -> bool:
    a = norm_answer(answer)
    return any(norm_answer(f) in a for f in forbidden)


def ranking_metrics(retrieved: Sequence[str], relevant: set[str], k: int) -> dict[str, float]:
    top = list(retrieved[:k])
    hits = [i for i, c in enumerate(top, start=1) if c in relevant]
    return {
        f"hit@{k}": 1.0 if hits else 0.0,
        f"recall@{k}": (len(set(top) & relevant) / len(relevant)) if relevant else 0.0,
        "rr": 1.0 / hits[0] if hits else 0.0,
    }


def percentile(values: Sequence[float], p: float) -> float:
    if not values:
        return float("nan")
    s = sorted(values)
    idx = max(0, min(len(s) - 1, round(p / 100 * (len(s) - 1))))
    return s[idx]


def mean(values: Iterable[float]) -> float:
    v = list(values)
    return statistics.fmean(v) if v else float("nan")


def rate(num: int, den: int) -> dict[str, Any]:
    return {"value": round(num / den, 4) if den else None, "num": num, "den": den}
