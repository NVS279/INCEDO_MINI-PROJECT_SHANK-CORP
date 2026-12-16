"""Deterministic follow-up rewriting: "What about L5?" -> a standalone question.

Inputs are the CURRENT user's own earlier questions in this conversation (the caller passes only
authorized history - the user's own turns; assistant answers are not used, so no evidence the user
could not see is ever re-injected). Output is text only: identity, authorization and dates are
decided by code from the trusted user context, never from the rewrite (spec 02-B).

Strategy (no LLM call):
  1. Slot substitution: if the follow-up names a value of a known slot type (grade L1-L5, office,
     plan tier, severity, IT priority, executive role, fiscal year/quarter, month), replace the
     value of the same type in the previous standalone question.
  2. Pronoun: replace "it/that/this" with the previous question's trailing object phrase
     ("...for a Sev1 incident" -> "a Sev1 incident").
  3. Otherwise anchor: keep the follow-up and append the previous question as context.
Guards: every identifier and explicit date of the follow-up must survive the rewrite; if not, the
original follow-up text is used unchanged.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from shank_assistant.retrieval.sparse import identifiers

_SLOTS: tuple[tuple[str, re.Pattern[str]], ...] = (
    # Document codes: same prefix = same slot (PRJ-001 -> PRJ-006, VEN-0007 -> VEN-0012).
    ("code", re.compile(r"\b[A-Z]{2,}-[A-Z0-9]+(?:-[A-Z0-9]+)*\b")),
    ("grade", re.compile(r"\bL[1-5]\b")),
    (
        "office",
        re.compile(
            r"\b(Hyderabad|Bengaluru|Bangalore|Pune|Singapore|London|HYD|BLR|PNQ|SIN|LON)\b", re.I
        ),
    ),
    ("plan", re.compile(r"\b(Gold|Silver|Bronze)\b", re.I)),
    ("severity", re.compile(r"\bSev\s?[1-4]\b", re.I)),
    ("priority", re.compile(r"\bP[1-4]\b")),
    ("role", re.compile(r"\b(CEO|CFO|CHRO|COO|CTO)\b")),
    ("fy", re.compile(r"\b(Q[1-4]\s*)?FY\s?\d{4}\s?[-/]\s?\d{2,4}\b", re.I)),
    (
        "month",
        re.compile(
            r"\b(January|February|March|April|May|June|July|August|September|October|"
            r"November|December)(\s+\d{4})?\b",
            re.I,
        ),
    ),
)
_LEAD = re.compile(
    r"^\s*(and|also|so|then|ok(ay)?|what about|how about|same for|and for|and what about|"
    r"what if it'?s|for)\b[\s,]*",
    re.I,
)


@dataclass(frozen=True)
class Rewrite:
    standalone: str
    method: str  # none | slot:<type> | anchor


def _prefix(m: re.Match[str]) -> str:
    return m.group(0).split("-", 1)[0]


def _slot_values(text: str) -> list[tuple[str, re.Match[str]]]:
    return [(name, m) for name, pat in _SLOTS for m in pat.finditer(text)]


def rewrite_followup(question: str, history: tuple[str, ...]) -> Rewrite:
    q = question.strip()
    if not history:
        return Rewrite(q, "none")
    prev = history[-1].strip()
    stripped = _LEAD.sub("", q).rstrip(" ?.!")
    new_slots = _slot_values(stripped)
    if new_slots:
        name, new = new_slots[0]
        for pname, old in _slot_values(prev):
            if pname == name and (name != "code" or _prefix(old) == _prefix(new)):
                out = prev[: old.start()] + new.group(0) + prev[old.end() :]
                return _guarded(q, out, f"slot:{name}")
    obj = _object_phrase(prev)
    if obj and _PRONOUN.search(q):
        return _guarded(q, _PRONOUN.sub(obj, q, count=1), "pronoun")
    return _guarded(q, f"{q} (follow-up to: {prev})", "anchor")


_PRONOUN = re.compile(r"\b(it|that|this|them|those)\b(?!\s+(is|was|are|were)\b)", re.I)
_OBJECT = re.compile(r"\b(?:for|of|in|on|about|under)\s+((?:an?|the)\s+)?([^?.!]+?)[?.!]*$", re.I)


def _object_phrase(prev: str) -> str:
    """The trailing prepositional object of the previous question ("a Sev1 incident")."""
    m = _OBJECT.search(prev.strip())
    if not m:
        return ""
    return ((m.group(1) or "") + m.group(2)).strip()


def _guarded(original: str, candidate: str, method: str) -> Rewrite:
    """Never drop an identifier or explicit date the user typed in the follow-up."""
    lost = [i for i in identifiers(original) if i not in candidate]
    if lost:
        return Rewrite(original, "none")
    return Rewrite(candidate, method)
