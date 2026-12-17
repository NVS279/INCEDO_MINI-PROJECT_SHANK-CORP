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

Phase 3 additions (still deterministic, no LLM):
  * a fiscal quarter ("Q1 FY2026-27") is the RANGE of that quarter (Q1 = April-June);
  * relative fiscal years ("last fiscal year", "previous FY", "this/current fiscal year", "next
    fiscal year") resolve against the request date to the same FY ranges;
  * `explicit` stays True for every date the user stated, so rewriting can never replace it.

Phase 7A additions (held-out failure analysis, fixed on DEV fixtures only):
  * a bare calendar year after a preposition ("in 2025", "logged in 2024", "during 2025") is the
    RANGE 1 January - 31 December of that year (it used to fall back to today, so the current
    version answered a past-year question);
  * a named or archived version ("version 1", "v2", "archived", "superseded", "original
    version", "first version") switches on compare mode, so the superseded document is kept
    and labelled (it used to be filtered out, so the model saw only the current version).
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
QFY = re.compile(r"\bQ([1-4])\s*(?:of\s+)?FY\s?(\d{4})\s?[-/]\s?(\d{2,4})\b", re.I)
YEAR = re.compile(
    r"\b(?:in|during|throughout|for|of)\s+(?:the\s+)?(?:calendar\s+year\s+)?((?:19|20)\d{2})\b(?![-/]\d)",
    re.I,
)
VERSION_REF = re.compile(
    r"\b(?:version|ver\.?)\s*(\d{1,2})\b|\bv(\d{1,2})\b|"
    r"\b(?:archived?|superseded|original|first|earlier|old|older|former)\s+(?:version|edition|policy)\b|"
    r"\barchived?\b|\bsuperseded\b",
    re.I,
)
REL_FY = re.compile(
    r"\b(last|previous|prior|this|current|next|coming)\s+(?:fiscal|financial)\s+year\b|"
    r"\b(last|previous|prior|this|current|next)\s+FY\b",
    re.I,
)
COMPARE = re.compile(
    r"\b(compare|comparison|changed?|changes|previous(ly)?|prior|earlier|old(er)?|"
    r"difference|differ|vs\.?|versus|historical|before and after|new and old|"
    # "history" only in its version sense: "chat history" / "ticket history" name a RECORD and
    # must not switch on compare mode (that let a superseded version through: G5-C011, P5
    # hardening). Version sense: "version/change/policy history", "history of the ...".
    r"(?:version|change|revision|policy|rule) history|history of)\b",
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
    calendar_year: bool = False  # the range is a calendar year ("in 2025"), not a fiscal year

    def label(self) -> str:
        """How the scope is shown to the model and the user."""
        if self.range_start is not None and self.calendar_year:
            start, end = self.range_start.isoformat(), self.as_of.isoformat()
            return f"calendar year {self.range_start.year} ({start} to {end})"
        if self.range_start is not None:
            fy = f"FY{self.range_start.year}-{str(self.as_of.year)[2:]}"
            return f"{fy} ({self.range_start.isoformat()} to {self.as_of.isoformat()})"
        return self.as_of.isoformat()


def fy_start_year(day: date) -> int:
    """Fiscal year runs 1 April - 31 March: 2026-12-01 is in FY2026-27 (start year 2026)."""
    return day.year if day.month >= 4 else day.year - 1


def _fy_end(m: re.Match[str], first: int, second: int) -> tuple[int, int] | None:
    y = int(m[first])
    tail = m[second]
    end = int(tail) if len(tail) == 4 else (y // 100) * 100 + int(tail)
    return (y, end) if end == y + 1 else None


def version_numbers(question: str) -> set[int]:
    """Policy versions the question names ("version 1", "v2")."""
    return {int(m[1] or m[2]) for m in VERSION_REF.finditer(question) if m[1] or m[2]}


def parse_temporal(question: str, default: date) -> TemporalScope:
    found: date | None = None
    start: date | None = None
    calendar = False
    try:
        if (m := QFY.search(question)) and (fy := _fy_end(m, 2, 3)):
            q = int(m[1])
            first_month = 4 + 3 * (q - 1)  # Q1 Apr-Jun, Q2 Jul-Sep, Q3 Oct-Dec, Q4 Jan-Mar
            y = fy[0] if first_month <= 12 else fy[1]
            first_month = first_month if first_month <= 12 else first_month - 12
            start = date(y, first_month, 1)
            last_month = first_month + 2
            nxt = date(y + (last_month // 12), last_month % 12 + 1, 1)
            found = date.fromordinal(nxt.toordinal() - 1)
        elif m := REL_FY.search(question):
            word = (m[1] or m[2]).lower()
            base = fy_start_year(default)
            y = (
                base - 1
                if word in ("last", "previous", "prior")
                else (base + 1 if word in ("next", "coming") else base)
            )
            start, found = date(y, 4, 1), date(y + 1, 3, 31)
        elif m := ISO.search(question):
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
        elif m := YEAR.search(question):
            y = int(m[1])
            start, found, calendar = date(y, 1, 1), date(y, 12, 31), True
            if found > default:  # the current year: up to today only (no future versions)
                found = default
    except ValueError:
        found = None  # impossible date like 2026-02-31: ignore rather than guess
    compare = bool(COMPARE.search(question) or VERSION_REF.search(question))
    return TemporalScope(found or default, found is not None, compare, start, calendar)
