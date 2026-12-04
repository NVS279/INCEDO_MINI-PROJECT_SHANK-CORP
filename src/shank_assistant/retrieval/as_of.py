"""Deterministic "as-of" date and comparison-intent detection (the S09 lesson from Phase 0).

The 3B model mis-applied a future-effective policy version when both versions were in its
context. So the *code* decides which policy version is in force, before the LLM sees anything:

  * an explicit date in the question ("as of 2026-12-01", "on 1 June 2025", "June 2025")
    or a fiscal year ("FY2025-26" -> its first day) sets the as-of date;
  * otherwise the as-of date is "today" (or a fixed date injected by evaluation);
  * comparison words ("changed", "previous", "compare", "vs", "old", "difference") switch on
    compare mode: every version effective on or before the as-of date is kept and labelled.
Future-effective versions are never used unless the as-of date reaches their effective date.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

MONTHS = {
    m: i
    for i, m in enumerate(
        [
            "january",
            "february",
            "march",
            "april",
            "may",
            "june",
            "july",
            "august",
            "september",
            "october",
            "november",
            "december",
        ],
        start=1,
    )
}
_MON = "|".join(list(MONTHS) + [m[:3] for m in MONTHS] + ["sept"])
ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
DMY = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MON})\.?,?\s+(\d{{4}})\b", re.I)
MDY = re.compile(rf"\b({_MON})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,\s*(\d{{4}})\b", re.I)
MY = re.compile(rf"\b({_MON})\.?\s+(\d{{4}})\b", re.I)
FY = re.compile(r"\bFY\s?(\d{4})\s?[-/]\s?(\d{2,4})\b", re.I)
COMPARE = re.compile(
    r"\b(compare|comparison|changed?|changes|previous(ly)?|prior|earlier|old(er)?|"
    r"difference|differ|vs\.?|versus|history|historical|before and after|new and old)\b",
    re.I,
)


def _month(token: str) -> int:
    t = token.lower().rstrip(".")
    return MONTHS.get(t) or next(v for k, v in MONTHS.items() if k.startswith(t[:3]))


@dataclass(frozen=True)
class TemporalScope:
    as_of: date
    explicit: bool
    compare: bool


def parse_temporal(question: str, default: date) -> TemporalScope:
    found: date | None = None
    try:
        if m := ISO.search(question):
            found = date(int(m[1]), int(m[2]), int(m[3]))
        elif m := DMY.search(question):
            found = date(int(m[3]), _month(m[2]), int(m[1]))
        elif m := MDY.search(question):
            found = date(int(m[3]), _month(m[1]), int(m[2]))
        elif m := FY.search(question):
            found = date(int(m[1]), 4, 1)  # fiscal year starts 1 April (facts.company.fiscal_year)
        elif m := MY.search(question):
            found = date(int(m[2]), _month(m[1]), 1)
    except ValueError:
        found = None  # impossible date like 2026-02-31: ignore rather than guess
    return TemporalScope(found or default, found is not None, bool(COMPARE.search(question)))
