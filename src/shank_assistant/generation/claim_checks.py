"""Deterministic claim checks added in Phase 7 (run after the quote and number checks).

1. unit binding   a number in the claim carries the SAME unit as that number in its source line
                  ("45 days" cannot be verified by a source "45 minutes" or "INR 45"). Fixes
                  the documented limitation where any unit inside a window counted, so a
                  neighbouring number's unit satisfied the check.
2. entity match   a question that names a typed entity (Sev3, L4, Gold plan, London office, Q2,
                  H1) is not answered by a claim whose source line is about a DIFFERENT member
                  of the same family and that never names the asked one (P3-052: a Sev1 MTTR
                  for a Sev3 question; D3-3). A claim that names the asked entity passes this
                  check and is then judged by NLI ("Sev3 is 6 hours" over a Sev1 line contradicts).
3. claim form     a claim that is a question, or a copy of a listed sub-question, is not an
                  answer even when its quote is real (P3-025; D3-6).
4. negation flip  a verified quote is negated but the claim is not ("not eligible" quoted for
                  "eligible"); resolved only by an NLI entailment, otherwise the claim is dropped.
                  The other direction (negative claim over an affirmative rule, "an L4 cannot get
                  an advance" over "L1 and L2 are eligible") is a legitimate closed-world answer
                  and is left to the NLI contradiction check.
All are pure functions: no model, no I/O, unit-tested with negative fixtures.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from functools import lru_cache

import yaml

from shank_assistant.core.config import PROJECT_ROOT

# --- 1. numbers with their units -----------------------------------------------------------------
_CURRENCY = {
    "inr": "inr", "rs": "inr", "rs.": "inr", "₹": "inr", "rupees": "inr", "rupee": "inr",
    "gbp": "gbp", "£": "gbp", "usd": "usd", "$": "usd", "sgd": "sgd", "s$": "sgd",
}  # fmt: skip
_TIME = {
    "minute": "minute", "minutes": "minute", "min": "minute", "mins": "minute",
    "hour": "hour", "hours": "hour", "hr": "hour", "hrs": "hour",
    "day": "day", "days": "day", "week": "week", "weeks": "week",
    "month": "month", "months": "month", "year": "year", "years": "year",
    "%": "percent", "percent": "percent", "per cent": "percent",
}  # fmt: skip
_PRE = r"(?P<pre>inr|rs\.?|₹|£|s\$|\$|usd|gbp|sgd)?\s*"
_NUMBER = r"(?P<num>(?<![\w.,])\d[\d,]*(?:\.\d+)?)"
_POST = (
    r"(?:\s*(?P<post>%|per cent|percent|inr|gbp|usd|sgd|rupees?"
    r"|(?:(?:business|working|calendar)\s+)?(?:minutes?|mins?|hours?|hrs?|days?|weeks?"
    r"|months?|years?))(?![a-z]))?"
)
_NUM_UNIT = re.compile(_PRE + _NUMBER + _POST, re.I)


def _canon_num(s: str) -> str:
    v = s.replace(",", "").rstrip(".")
    if "." in v:
        v = v.rstrip("0").rstrip(".")
    return v.lstrip("0") or "0"


def number_units(text: str) -> list[tuple[str, str | None]]:
    """[(canonical number, unit class or None)] for every number in `text`."""
    out: list[tuple[str, str | None]] = []
    for m in _NUM_UNIT.finditer(text):
        unit = None
        if m.group("pre"):
            unit = _CURRENCY.get(m.group("pre").lower())
        post = (m.group("post") or "").lower()
        if post:
            last = post.split()[-1]
            unit = _TIME.get(post) or _TIME.get(last) or _CURRENCY.get(post) or unit
        out.append((_canon_num(m.group("num")), unit))
    return out


def unit_mismatch(claim: str, support: Iterable[str], question: str) -> str | None:
    """The first claim number whose unit contradicts every occurrence of it in the support."""
    asked = {n for n, _ in number_units(question)}
    src: dict[str, set[str | None]] = {}
    for line in support:
        for n, u in number_units(line):
            src.setdefault(n, set()).add(u)
    for n, u in number_units(claim):
        if u is None or n in asked or n not in src:
            continue  # missing numbers are the number check's job
        units = src[n]
        if u not in units and None not in units:
            return f"{n} {u} vs source {sorted(x or '' for x in units)}"
    return None


_UPPER = {
    "up to": False,
    "upto": False,
    "at most": False,
    "not more than": False,
    "maximum of": False,
    "max": False,
    "below": True,
    "under": True,
    "less than": True,
}
_LOWER = {"above": True, "over": True, "more than": True, "exceeding": True,
          "greater than": True, "at least": False, "minimum of": False, "from": False}  # fmt: skip
_BOUND = re.compile(
    r"\b(" + "|".join(sorted({*_UPPER, *_LOWER}, key=len, reverse=True)) + r")\b\s*"
    r"(inr|rs\.?|₹|£|\$|usd|gbp|sgd)?\s*(\d[\d,]*(?:\.\d+)?)",
    re.I,
)


_CHANGE = re.compile(
    r"\bfrom\s+(?:inr|rs\.?|₹|£|\$|usd|gbp|sgd)?\s*\d[\d,]*(?:\.\d+)?(?:\s+[a-z()%-]+){0,4}?\s+to\s+",
    re.I,
)
# Numbers that NAME something (a version, fiscal year, grade, priority, quarter, year) are not
# quantities: never range-checked as if they were amounts (P7A: "version 2" vs "from 180").
_IDENT = re.compile(
    # a fiscal-year / year range first, both ends: FY2026-27, 2025-26 (dev G5-R045/R065: "27"
    # was range-checked against "up to 3 days")
    r"\b(?:fy\s?)?((?:19|20)\d{2})\s?[-/]\s?(\d{2}(?:\d{2})?)\b"
    r"|\b(?:version|ver\.?|v|fy|grade|level|l|p|sev(?:erity)?|q|h|tier|phase|step|section)\s*-?\s*(\d+)\b"
    r"|\b((?:19|20)\d{2})\b",
    re.I,
)


def identifier_numbers(text: str) -> set[str]:
    return {g for m in _IDENT.finditer(text) for g in m.groups() if g}


def range_check(values: Iterable[tuple[str, str | None]], support: Iterable[str]) -> str:
    """A claim that applies a source RULE to a value taken from the question ("a purchase of
    INR 3,00,000 is approved by ...") is checked against the bounds its cited line states
    ("Up to 5,00,000", "Above 25,00,000"). Returns "violates" (the value is outside a bound),
    "within" (bounds found, all satisfied) or "none" (no comparable bound: unknown)."""
    bounds: list[tuple[str, str | None, float]] = []
    for line in support:
        # "reduced from 180 days to 90 days" states a CHANGE, not a lower bound (P7A: a valid
        # version-change claim was dropped as range_mismatch).
        line = _CHANGE.sub(" ", line)
        for m in _BOUND.finditer(line):
            unit = _CURRENCY.get((m.group(2) or "").lower()) if m.group(2) else None
            bounds.append((m.group(1).lower(), unit, float(_canon_num(m.group(3)))))
    seen = False
    for num, unit in values:
        v = float(num)
        for kind, bunit, n in bounds:
            if unit and bunit and unit != bunit:
                continue
            seen = True
            if kind in _UPPER and (v >= n if _UPPER[kind] else v > n):
                return "violates"
            if kind in _LOWER and (v <= n if _LOWER[kind] else v < n):
                return "violates"
    return "within" if seen else "none"


# --- 2. typed entities ---------------------------------------------------------------------------
_REGEX_FAMILIES: dict[str, re.Pattern[str]] = {
    "severity": re.compile(r"\bsev(?:erity)?[\s-]?([1-5])\b", re.I),
    "grade": re.compile(r"\b(?:grade\s+)?l([1-9])\b", re.I),
    "quarter": re.compile(r"\bq([1-4])\b", re.I),
    "half": re.compile(r"\bh([12])\b", re.I),
}


@lru_cache(maxsize=1)
def _name_families() -> dict[str, dict[str, str]]:
    """data/verification_entities.yaml: family -> {alias (lower) -> canonical}."""
    raw = yaml.safe_load(
        (PROJECT_ROOT / "data" / "verification_entities.yaml").read_text(encoding="utf-8")
    )
    fams: dict[str, dict[str, str]] = {}
    for fam, members in (raw.get("families") or {}).items():
        fams[fam] = {
            a.lower(): canon for canon, aliases in members.items() for a in [canon, *aliases]
        }
    return fams


def entities(text: str) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for fam, rx in _REGEX_FAMILIES.items():
        vals = {m.group(1) for m in rx.finditer(text)}
        if vals:
            out[fam] = vals
    low = text.lower()
    for fam, aliases in _name_families().items():
        vals = {
            canon
            for alias, canon in aliases.items()
            if re.search(rf"(?<![\w-]){re.escape(alias)}(?![\w-])", low)
        }
        if vals:
            out[fam] = vals
    return out


def entity_mismatch(question: str, claim: str, support: Iterable[str]) -> str | None:
    asked = entities(question)
    if not asked:
        return None
    in_claim = entities(claim)
    in_src = entities(" ".join(support))
    for fam, want in asked.items():
        mine, have = in_claim.get(fam, set()), in_src.get(fam, set())
        if mine & want:
            # The claim names the asked entity. If its sources are only about OTHER members and
            # the claim never names them, it re-labels another entity's value ("Sev1 is 12 h"
            # over a Sev2 row). Naming them ("an L4 cannot; only L1 and L2") is left to NLI.
            if have and not (have & want) and not (mine & have):
                return f"{fam}: claim relabels {sorted(have)} as {sorted(want)}"
            continue
        if mine:
            return f"{fam}: claim names {sorted(mine)}, asked {sorted(want)}"
        if have and not (have & want):
            return f"{fam}: source is about {sorted(have)}, asked {sorted(want)}"
    return None


# --- 3. claim form -------------------------------------------------------------------------------
_WS = re.compile(r"[\W_]+")


def _key(s: str) -> str:
    return _WS.sub(" ", s.lower()).strip()


# A "claim" that only reports what the sources do NOT say is a refusal in disguise, not a fact
# (P7A): it must not turn an unanswerable question into an "answered" one.
_ABSENCE = re.compile(
    r"\b(?:does|do|did)\s*(?:not|n't)\s+(?:specify|mention|state|say|provide|include|contain|"
    r"list|indicate|cover|define)\b|\b(?:is|are|was|were)\s+not\s+(?:specified|mentioned|stated|"
    r"provided|listed|defined|covered)\b|\bno\s+(?:information|details?|mention)\b",
    re.I,
)


def claim_form_problem(claim: str, subquestions: Iterable[str] = ()) -> str | None:
    t = claim.strip()
    if t.endswith("?"):
        return "claim_is_question"
    if _ABSENCE.search(t):
        return "claim_states_absence"
    k = _key(t)
    if k and any(k == _key(q) for q in subquestions):
        return "claim_copies_subquestion"
    return None


# --- 4. negation ---------------------------------------------------------------------------------
_NEG = re.compile(r"\b(?:not|no|never|none|cannot|neither|nor|ineligible|prohibited)\b|n't\b", re.I)
# Bound idioms are wording, not negation: "not less than $684" = "at least / minimum $684"
# (P7A: G5-T013-type false drop). Removed before any negation test.
_BOUND_IDIOM = re.compile(
    r"\b(?:not|no)\s+(?:less|more|fewer|later|earlier|greater|lower|higher|sooner)\s+than\b"
    r"|\bnot\s+(?:to\s+)?exceed(?:ing|s)?\b|\bno\s+(?:later|sooner)\b",
    re.I,
)


def _strip_idioms(text: str) -> str:
    return _BOUND_IDIOM.sub(" ", text)


def negated(text: str) -> bool:
    return _NEG.search(_strip_idioms(text)) is not None


_WORD = re.compile(r"[a-z][a-z-]{3,}")


def _governed(quote: str) -> set[str]:
    """Content words (5-char stems) within three words after each negation in `quote`."""
    out: set[str] = set()
    quote = _strip_idioms(quote)
    for m in _NEG.finditer(quote):
        tail = quote[m.end() : m.end() + 40].lower()
        out |= {w[:5] for w in _WORD.findall(tail)[:3]}
    return out


def negation_flip(claim: str, quotes: Iterable[str]) -> bool:
    """A quote negates something the claim affirms: a negation in the quote governs a content
    word the claim also uses ("not eligible" vs "eligible"). A negation elsewhere in the quote
    ("When: Sev1 not restored after 4 hours" for "Level 3 is the Head of Service Delivery") is
    irrelevant to the claim (P7 dev false drop G5-R007). This is a HEURISTIC suspicion (a
    wording test), not a deterministic contradiction: the verifier lets NLI entailment resolve
    it, whereas deterministic contradictions (numbers, units, entities, ranges) are final before
    NLI runs. Bound idioms ("not less than") are not negations (P7A)."""
    if negated(claim):
        return False
    words = {w[:5] for w in _WORD.findall(claim.lower())}
    return any(_governed(q) & words for q in quotes)
