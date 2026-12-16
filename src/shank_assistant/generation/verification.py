"""Model output schema + deterministic claim verification (provisional baseline, no NLI yet).

The model proposes claims with (evidence id, quote). Code then decides what survives:
  1. schema: the JSON must validate against `AnswerDraft` (one bounded repair attempt upstream);
  2. citation exists: the evidence id was actually given to the model for THIS request;
  3. quote is real: ignoring only whitespace and quote-mark/dash style, the quote (or its
     ellipsis-separated parts, in order) occurs in the cited chunk; a "Key: value | Key: value"
     table-row quote may skip cells, but its cells must then lie, in order, inside ONE source
     row; the citation shows the exact source text of that span and its document offsets;
  4. numbers: every number in the claim appears in the source line(s) of its verified quotes
     (the table row / OCR line / paragraph) or in the question; a cited document's own title
     quoted in the claim ("... Policy (Version 2)") is not a claimed number;
  5. output guard: URLs, markdown links/images and HTML are stripped from claim text.
A claim failing 2-4 is dropped; no claim survives => refusal. There is no semantic entailment
check yet (NLI arrives in Phase 7), so "supported" here means "quoted and numerically
consistent", which is necessary but not sufficient. The result is labelled accordingly.
"""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left
from dataclasses import dataclass, field

from pydantic import BaseModel, Field, ValidationError

from shank_assistant.ingestion.normalize import ASCII_PUNCT
from shank_assistant.retrieval.dense import Evidence

PROVISIONAL_LABEL = (
    "Provisional baseline verification: exact-quote and number checks only, no entailment (NLI) "
    "check yet. Local developer testing only."
)
MAX_QUOTE_CHARS = 400


class DraftCitation(BaseModel):
    evidence_id: str = Field(max_length=8)
    quote: str = Field(max_length=2000)


class DraftClaim(BaseModel):
    text: str = Field(max_length=1000)
    citations: list[DraftCitation] = Field(default_factory=list, max_length=4)


class AnswerDraft(BaseModel):
    answerable: bool
    claims: list[DraftClaim] = Field(default_factory=list, max_length=6)
    refusal_reason: str = Field(default="", max_length=500)


ANSWER_SCHEMA = AnswerDraft.model_json_schema()


def parse_draft(raw: str) -> AnswerDraft | None:
    try:
        return AnswerDraft.model_validate_json(raw.strip())
    except ValidationError:
        return None


_WS = re.compile(r"\s+")
# Digits glued to letters still count ("INR3,500" from OCR, "L3"): a number is any digit run
# not continuing another number. Indian grouping ("1,50,000") and decimals are normalised.
_NUM = re.compile(r"(?<![\d.,])\d[\d,]*(?:\.\d+)?")
_URL = re.compile(r"!?\[([^\]]*)\]\([^)]*\)|https?://\S+|www\.\S+|<[^>]+>")


def norm_for_match(s: str) -> str:
    t = unicodedata.normalize("NFKC", s)
    return _WS.sub(" ", t.translate(ASCII_PUNCT)).strip()


def numbers_in(s: str) -> set[str]:
    out = set()
    for m in _NUM.findall(s):
        v = m.replace(",", "").rstrip(".")
        if "." in v:
            v = v.rstrip("0").rstrip(".")
        out.add(v.lstrip("0") or "0")
    return out


def clean_claim_text(s: str) -> str:
    return _WS.sub(" ", _URL.sub(lambda m: m.group(1) or "", s)).strip()


@dataclass(frozen=True)
class VerifiedCitation:
    evidence: Evidence
    quote: str
    start_in_doc: int
    end_in_doc: int


@dataclass
class VerifiedClaim:
    text: str
    citations: list[VerifiedCitation]


@dataclass
class VerificationReport:
    claims: list[VerifiedClaim] = field(default_factory=list)
    dropped_claims: int = 0
    citations_total: int = 0
    citations_verified: int = 0
    failures: list[str] = field(default_factory=list)


# Tesseract noise glyphs that carry no meaning in this corpus ("L1° INR 2,000"); ignored on BOTH
# sides of a match, like whitespace. Digits, letters and real punctuation are never folded.
_OCR_NOISE = frozenset("°¦")


def _squash(s: str) -> tuple[str, list[int]]:
    """`s` without whitespace (quote marks/dashes ASCII-folded, 1:1) + map back to `s` offsets.

    Matching ignores whitespace only, so a quote still matches when the model joins OCR lines
    or table cells differently ("(INRper day)L1INR2,000" vs "(INRper day)\\nL1INR2,000"). Every
    other character, including case, digits and punctuation, must match exactly.
    """
    folded = s.translate(ASCII_PUNCT)
    keep = [i for i, ch in enumerate(folded) if not ch.isspace() and ch not in _OCR_NOISE]
    return "".join(folded[i] for i in keep), keep


def locate_quote(quote: str, chunk_text: str) -> tuple[int, int] | None:
    """(start, end) of the quoted source text inside `chunk_text`, or None.

    An ellipsis ("..." or U+2026) in the quote marks omitted text: leading/trailing ones are
    ignored and inner ones split the quote into parts that must appear in order. The returned
    span runs from the first part to the last, so the citation always shows real source text.
    """
    q = unicodedata.normalize("NFKC", quote)  # NFKC turns U+2026 into "..."
    if len(q.strip()) > MAX_QUOTE_CHARS:
        return None
    parts = [_squash(p.strip(" \"'"))[0] for p in q.split("...")]
    parts = [p for p in parts if p]
    if not parts or sum(len(p) for p in parts) < 3:
        return None
    hay, back = _squash(chunk_text)
    found = _find_parts(hay, parts, 0, len(hay))
    if found is None and "|" in q:
        found = _find_row_cells(q, chunk_text, hay, back)
    if found is None:
        return None
    first, last = found
    return back[first], back[last - 1] + 1


def _find_parts(hay: str, parts: list[str], lo: int, hi: int) -> tuple[int, int] | None:
    """(start, end) in `hay` of `parts` found in order within hay[lo:hi], else None."""
    first = pos = hay.find(parts[0], lo, hi)
    if first < 0:
        return None
    pos += len(parts[0])
    for p in parts[1:]:
        nxt = hay.find(p, pos, hi)
        if nxt < 0:
            return None
        pos = nxt + len(p)
    return first, pos


def _find_row_cells(q: str, text: str, hay: str, back: list[int]) -> tuple[int, int] | None:
    """A table-row quote that skipped cells ("Office: PNQ | Annual leave: 18" for a row that
    also has a "Governing policy" cell): every quoted cell must occur, in order, inside ONE
    source line, so cells of different rows can never be stitched into one quote."""
    cells = [_squash(c.strip(" \"'"))[0] for c in re.split(r"\||\.\.\.", q)]
    cells = [c for c in cells if any(ch.isalnum() for ch in c)]
    if len(cells) < 2 or len(cells[0]) < 3:
        return None
    line_start = 0
    for line in text.split("\n"):
        line_end = line_start + len(line)
        # squashed index range of this line (`back` is sorted: squashed -> source offsets)
        lo, hi = bisect_left(back, line_start), bisect_left(back, line_end)
        if hi > lo and (hit := _find_parts(hay, cells, lo, hi)) is not None:
            return hit
        line_start = line_end + 1
    return None


def _source_lines(text: str, start: int, end: int) -> str:
    """The full line(s) of `text` that the span [start,end) touches: one table row, one OCR
    line or one paragraph. Numbers in a claim must come from here (or the question), so a
    claim cannot borrow a value from a different row of the same table chunk."""
    line_start = text.rfind("\n", 0, start) + 1
    nl = text.find("\n", end)
    return text[line_start : len(text) if nl < 0 else nl]


def cited_line(vc: VerifiedCitation) -> str:
    """The whole source line(s) a verified citation sits in (its table row / paragraph)."""
    base = vc.evidence.chunk.char_start
    return _source_lines(vc.evidence.chunk.text, vc.start_in_doc - base, vc.end_in_doc - base)


def _without_titles(text: str, cites: list[VerifiedCitation]) -> str:
    """Claim text minus verbatim titles of its cited documents: "per the 'Expense Policy
    (Version 2)'" names the source, it does not claim the number 2. Only exact titles of
    documents the claim cites are removed, so a stray number elsewhere is still checked."""
    for t in {c.evidence.doc.title for c in cites}:
        if t:
            text = text.replace(t, " ")
    return text


def verify(draft: AnswerDraft, mapping: dict[str, Evidence], question: str) -> VerificationReport:
    rep = VerificationReport()
    allowed_numbers = numbers_in(question)
    for claim in draft.claims:
        text = clean_claim_text(claim.text)
        good: list[VerifiedCitation] = []
        support: list[str] = []
        for c in claim.citations:
            rep.citations_total += 1
            ev = mapping.get(c.evidence_id.strip().upper())
            if ev is None:
                rep.failures.append("unknown_evidence_id")
                continue
            span = locate_quote(c.quote, ev.chunk.text)
            if span is None:
                rep.failures.append("quote_not_found")
                continue
            s, e = span
            start = ev.chunk.char_start + s  # chunk text is an exact slice of the document
            good.append(VerifiedCitation(ev, ev.chunk.text[s:e], start, ev.chunk.char_start + e))
            support.append(_source_lines(ev.chunk.text, s, e))
            rep.citations_verified += 1
        if not text or not good:
            rep.dropped_claims += 1
            rep.failures.append("claim_without_verified_citation" if text else "empty_claim")
            continue
        supported = set().union(*(numbers_in(x) for x in support))
        if numbers_in(_without_titles(text, good)) - supported - allowed_numbers:
            rep.dropped_claims += 1
            rep.failures.append("number_not_in_source_line")
            continue
        rep.claims.append(VerifiedClaim(text, good))
    return rep
