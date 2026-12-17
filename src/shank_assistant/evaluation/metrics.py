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


_NUM_LABEL = re.compile(r"^[$£₹]?\s*-?\d[\d,]*(?:\.\d+)?\s*%?$")
_NUM_TOKEN = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?(?![\d])")
_NUM_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}  # fmt: skip
# A unit label may be written in several ways; any synonym within the window counts.
UNIT_SYNONYMS: dict[str, tuple[str, ...]] = {
    "inr": ("inr", "₹", "rs.", "rupee"),
    "gbp": ("gbp", "£"),
    "$": ("$", "usd", "dollar"),
    "%": ("%", "percent"),
    "days": ("day",),
    "hours": ("hour", "hrs"),
    "minutes": ("minute", "min"),
    "weeks": ("week",),
    "years": ("year",),
    "characters": ("character", "char"),
    "items": ("item",),
    "times": ("times", "x", "\u00d7"),  # multiplication sign
}
UNIT_WINDOW = 30


def _num(s: str) -> float | None:
    s = s.strip().lower()
    if s in _NUM_WORDS:
        return float(_NUM_WORDS[s])
    t = re.sub(r"[$£₹%,\s]", "", s)
    try:
        return float(t)
    except ValueError:
        return None


def _value_positions(answer: str, value: float) -> list[tuple[int, int]]:
    spans = [
        m.span()
        for m in _NUM_TOKEN.finditer(answer)
        if (v := _num(m.group())) is not None and abs(v - value) < 1e-9
    ]
    for w, n in _NUM_WORDS.items():
        if n == value:
            spans += [m.span() for m in re.finditer(rf"\b{w}\b", answer, re.I)]
    return spans


UNIT_PREFIX_WINDOW = 12
_CURRENCY_TAIL = re.compile(r"(?:inr|rs\.?|₹|£|\$|usd|gbp|sgd)\s*$")


def _unit_near(answer: str, span: tuple[int, int], unit: str) -> bool:
    """The unit must belong to THIS number (P7 fix of the documented limitation): it follows the
    number before the next number (within UNIT_WINDOW chars) or shortly precedes it ("INR 500",
    "(days): 18") after the previous number. A neighbouring number's unit no longer counts."""
    syns = UNIT_SYNONYMS.get(unit.lower(), (unit.lower(),))
    nxt = _NUM_TOKEN.search(answer, span[1])
    end = min(span[1] + UNIT_WINDOW, nxt.start() if nxt else len(answer))
    prev_end = max((m.end() for m in _NUM_TOKEN.finditer(answer, 0, span[0])), default=0)
    start = max(span[0] - UNIT_PREFIX_WINDOW, prev_end)
    after, before = answer[span[1] : end].lower(), answer[start : span[0]].lower()
    if nxt is not None and end == nxt.start():  # "45 or INR 500": INR is 500's prefix
        after = _CURRENCY_TAIL.sub("", after)
    return any(x in after or x in before for x in syns)


def strict_match(answer: str, expected: str, unit: str | None = None) -> bool:
    """Phase 5 answer matching (errata v1.2). Numbers are compared by VALUE as whole tokens
    ("3" does not match "30", "13", "2023" or "3,500"; "five" matches "5"); a percent label
    needs a "%"; a listed unit must appear within UNIT_WINDOW characters. Text labels must
    match on word boundaries ("HR" does not match "three")."""
    e = expected.strip()
    value = _num(e) if (_NUM_LABEL.match(e) or e.lower() in _NUM_WORDS) else None
    if value is not None:
        need = unit or ("%" if e.endswith("%") else None)
        spans = _value_positions(answer, value)
        return any(need is None or _unit_near(answer, sp, need) for sp in spans)
    a, n = norm_answer(answer), norm_answer(e)
    return re.search(rf"(?<!\w){re.escape(n)}(?!\w)", a) is not None


def strict_contains_all(
    answer: str, expected: Iterable[str], units: dict[str, str] | None = None
) -> bool:
    u = units or {}
    return all(strict_match(answer, e, u.get(e)) for e in expected)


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
    retrieved: Sequence[tuple[str, str]],
    gold: Sequence[tuple[str, str]],
    alternatives: Sequence[Sequence[tuple[str, str]]] = (),
) -> list[set[int]]:
    """For each retrieved (doc_id, normalized text), the indexes of gold refs it contains.
    Gold snippets must already be normalized the same way as the texts. `alternatives[i]` are
    post-hoc adjudicated (doc, snippet) pairs that also satisfy ref i (normalized likewise)."""
    options = [
        [ref, *(alternatives[i] if i < len(alternatives) else ())] for i, ref in enumerate(gold)
    ]
    return [
        {i for i, opts in enumerate(options) if any(d == gd and s in txt for gd, s in opts)}
        for d, txt in retrieved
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
