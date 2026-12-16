"""Near-duplicate detection for the corpus ("no duplicates or derivative inflation").

Documents are compared on word 5-gram shingles of their parsed text. A pair is flagged when the
Jaccard similarity exceeds 0.5 or when one document is >= 80% contained in the other (a subset
view of another document). Deterministic, no models; used by scripts/check_corpus_distinct.py
and the P5 corpus test.
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Mapping

JACCARD_MAX = 0.5
CONTAINMENT_MAX = 0.8
MIN_SHINGLES = 20


def shingles(text: str, n: int = 5) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {" ".join(words[i : i + n]) for i in range(max(0, len(words) - n + 1))}


def near_duplicates(texts: Mapping[str, str]) -> list[tuple[str, str, float, float]]:
    """(doc_a, doc_b, jaccard, containment) for every flagged pair, most similar first."""
    sh = {k: shingles(v) for k, v in texts.items()}
    out: list[tuple[str, str, float, float]] = []
    for a, b in itertools.combinations(sorted(sh), 2):
        sa, sb = sh[a], sh[b]
        if len(sa) < MIN_SHINGLES or len(sb) < MIN_SHINGLES:
            continue
        inter = len(sa & sb)
        jac = inter / len(sa | sb)
        con = inter / min(len(sa), len(sb))
        if jac > JACCARD_MAX or con >= CONTAINMENT_MAX:
            out.append((a, b, round(jac, 3), round(con, 3)))
    return sorted(out, key=lambda r: (-r[2], -r[3]))
