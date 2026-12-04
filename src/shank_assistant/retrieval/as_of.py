"""Deterministic "as-of" date and comparison-intent detection (the S09 lesson from Phase 0).

The 3B model mis-applied a future-effective policy version when both versions were in its
context. So the *code* decides which policy version is in force, before the LLM sees anything:

  * an explicit date in the question ("as of 2026-12-01", "on 1 June 2025", "June 2025") sets
    the as-of date;
  * a fiscal year without a date ("in FY2026-27") is a RANGE (1 April to 31 March): every
    version in force at any time in that year is kept and labelled (Phase 2 fix: P1 used the
    FY's first day, which picked only the old version when a policy changed mid-year);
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
    # Set for a fiscal-year question: the range is [range_start, as_of].
    range_start: date | None = None

    def label(self) -> str:
        """How the scope is shown to the model and the user."""
        if self.range_start is not None:
            fy = f"FY{self.range_start.year}-{str(self.as_of.year)[2:]}"
            return f"{fy} ({self.range_start.isoformat()} to {self.as_of.isoformat()})"
        return self.as_of.isoformat()


def parse_temporal(question: str, default: date) -> TemporalScope:
    found: date | None = None
    start: date | None = None
    try:
        if m := ISO.search(question):
            found = date(int(m[1]), int(m[2]), int(m[3]))
        elif m := DMY.search(question):
            found = date(int(m[3]), _month(m[2]), int(m[1]))
        elif m := MDY.search(question):
            found = date(int(m[3]), _month(m[1]), int(m[2]))
        elif m := FY.search(question):
            # Fiscal year 1 April - 31 March (facts.company.fiscal_year). Two-digit end year must
            # follow the start year, otherwise the label is malformed and ignored.
            y = int(m[1])
            end = int(m[2]) if len(m[2]) == 4 else (y // 100) * 100 + int(m[2])
            if end == y + 1:
                start, found = date(y, 4, 1), date(y + 1, 3, 31)
        elif m := MY.search(question):
            found = date(int(m[2]), _month(m[1]), 1)
    except ValueError:
        found = None  # impossible date like 2026-02-31: ignore rather than guess
    return TemporalScope(found or default, found is not None, bool(COMPARE.search(question)), start)
