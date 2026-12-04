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


# ---- Phase 2: evidence-level retrieval metrics (comparable across chunkers) -----------------
# A gold reference is (document, snippet). It is "retrieved at rank r" when the chunk at rank r
# is from that document and contains the whole snippet. Counting gold references instead of
# chunks keeps scores comparable when chunkers cut the same text into different numbers of
# chunks (chunk-level recall rewards splitting evidence into many overlapping chunks).


def satisfied_refs(
    retrieved: Sequence[tuple[str, str]], gold: Sequence[tuple[str, str]]
) -> list[set[int]]:
    """For each retrieved (doc_id, normalized text), the indexes of gold refs it contains.
    Gold snippets must already be normalized the same way as the texts."""
    return [
        {i for i, (gd, snip) in enumerate(gold) if d == gd and snip in txt} for d, txt in retrieved
    ]


def evidence_metrics(sat: Sequence[set[int]], n_gold: int, ks: Sequence[int]) -> dict[str, float]:
    import math

    out: dict[str, float] = {}
    first = next((r for r, s in enumerate(sat, start=1) if s), None)
    out["rr"] = 1.0 / first if first else 0.0
    for k in ks:
        got = set().union(*sat[:k]) if sat[:k] else set()
        out[f"recall@{k}"] = len(got) / n_gold if n_gold else 0.0
        out[f"hit@{k}"] = 1.0 if got else 0.0
    kmax = max(ks)
    seen: set[int] = set()
    dcg = 0.0
    for r, s in enumerate(sat[:kmax], start=1):
        new = s - seen
        seen |= s
        dcg += len(new) / math.log2(r + 1)
    ideal = sum(1 / math.log2(i + 1) for i in range(1, min(n_gold, kmax) + 1))
    out[f"ndcg@{kmax}"] = dcg / ideal if ideal else 0.0
    return out
