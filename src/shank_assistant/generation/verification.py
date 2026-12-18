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
  Phase 7 (generation/claim_checks.py, generation/nli.py):
  6. claim form: a question or a copied sub-question is not a claim;
  7. units: each claim number carries the unit its source gives that number;
  8. entities: a claim answering about Sev1 / L2 / Silver / Pune for a question about Sev3 / L4 /
     Gold / London is dropped;
  9. NLI (local cross-encoder, if installed): a claim the cited source lines CONTRADICT
     (p >= threshold) is dropped; a negation flip (quote negated, claim not) needs entailment.
A claim failing any check is dropped; no claim survives => refusal. Deterministic checks always
run first and win; NLI can only remove claims, never rescue them.
"""

from __future__ import annotations

import json
import re
import unicodedata
from bisect import bisect_left
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import BaseModel, Field, ValidationError

from shank_assistant.generation.claim_checks import (
    claim_form_problem,
    entity_mismatch,
    identifier_numbers,
    negation_flip,
    number_units,
    range_check,
    unit_mismatch,
)
from shank_assistant.ingestion.normalize import ASCII_PUNCT
from shank_assistant.retrieval.dense import Evidence

PROVISIONAL_LABEL = (
    "Verified against the cited sources: exact quotes, numbers with units, entities and a local "
    "entailment (NLI) check. Automated verification can still miss errors; check the citations."
)
NO_NLI_LABEL = (
    "Verified against the cited sources: exact quotes, numbers with units and entities. The "
    "entailment (NLI) check was unavailable for this answer; check the citations."
)
NLI_PREMISE_CHARS = 700


class NliScorer(Protocol):
    def score(self, pairs: list[tuple[str, str]]) -> list[Any]: ...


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


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I)


def parse_draft(raw: str) -> AnswerDraft | None:
    """Strict schema, tolerant envelope (P7): a ```json fence, JSON null for the optional
    "refusal_reason" (Gemini) and stray non-object entries in "claims" (gpt-oss) are normalised;
    every claim and citation must still match the schema exactly."""
    text = _FENCE.sub("", raw.strip())
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if isinstance(data, dict):
        if data.get("refusal_reason") is None:
            data["refusal_reason"] = ""
        if data.get("claims") is None:
            data["claims"] = []
        elif isinstance(data["claims"], list):
            # stray non-object entries ("", null) carry no claim; observed from gpt-oss (P7)
            data["claims"] = [c for c in data["claims"] if isinstance(c, dict)]
    try:
        return AnswerDraft.model_validate(data)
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
    nli: str = ""  # entailment | neutral | contradiction | "" (not run)


@dataclass
class VerificationReport:
    claims: list[VerifiedClaim] = field(default_factory=list)
    dropped_claims: int = 0
    citations_total: int = 0
    citations_verified: int = 0
    failures: list[str] = field(default_factory=list)
    nli_used: bool = False
    nli_labels: dict[str, int] = field(default_factory=dict)


# Tesseract noise glyphs that carry no meaning in this corpus ("L1° INR 2,000"); ignored on BOTH
# sides of a match, like whitespace. Digits, letters and real punctuation are never folded.
_OCR_NOISE = frozenset("°¦")
# Scanned (OCR) sources only (Phase 7C): stray separator glyphs Tesseract inserts ("L1-L2 hire |
# :", "L4. 1,500") are ignored on both sides. Letters and digits must still match in order, and a
# period between two digits (a decimal point) is never ignored.
_OCR_SOFT = frozenset(":|~_`'\u00b4")
# Phase 7B: hosted models write typographic hyphens ("one\u2011time", non-breaking hyphen) where
# the source has "-". Quote matching treats every hyphen/dash/minus code point as "-" (1:1, so the
# offset map is unchanged). Ingestion normalisation is NOT changed (index stays as built).
_DASH_FOLD = str.maketrans(
    dict.fromkeys(map(chr, (0x2010, 0x2011, 0x2012, 0x2015, 0x2212, 0xFE63, 0xFF0D)), "-")
)


def _squash(s: str, ocr: bool = False) -> tuple[str, list[int]]:
    """`s` without whitespace (quote marks/dashes ASCII-folded, 1:1) + map back to `s` offsets.

    Matching ignores whitespace only, so a quote still matches when the model joins OCR lines
    or table cells differently ("(INRper day)L1INR2,000" vs "(INRper day)\\nL1INR2,000"). Every
    other character (digits and punctuation) must match exactly; case is folded (Phase 7C).
    """
    folded = s.translate(ASCII_PUNCT).translate(_DASH_FOLD)
    keep = [i for i, ch in enumerate(folded) if not ch.isspace() and ch not in _OCR_NOISE]
    if ocr:
        keep = [i for i in keep if not _ocr_soft(folded, i)]
    # Phase 7C: letter case is ignored too ("Monthly Fee" for "Monthly fee"); every word, digit
    # and punctuation mark must still match, and the citation shows the source's own text.
    return "".join(_lower1(folded[i]) for i in keep), keep


def _ocr_soft(s: str, i: int) -> bool:
    ch = s[i]
    if ch in _OCR_SOFT:
        return True
    if ch == ".":
        decimal = 0 < i < len(s) - 1 and s[i - 1].isdigit() and s[i + 1].isdigit()
        return not decimal
    return False


def _lower1(ch: str) -> str:
    """Lower-case one character, keeping the 1:1 offset map (the few Unicode letters that
    lower-case to two characters, e.g. U+0130, stay as they are)."""
    low = ch.lower()
    return low if len(low) == 1 else ch


def locate_quote(quote: str, chunk_text: str, ocr: bool = False) -> tuple[int, int] | None:
    """(start, end) of the quoted source text inside `chunk_text`, or None.

    An ellipsis ("..." or U+2026) in the quote marks omitted text: leading/trailing ones are
    ignored and inner ones split the quote into parts that must appear in order. The returned
    span runs from the first part to the last, so the citation always shows real source text.
    """
    q = unicodedata.normalize("NFKC", quote)  # NFKC turns U+2026 into "..."
    if len(q.strip()) > MAX_QUOTE_CHARS:
        return None
    parts = [_squash(p.strip(" \"'"), ocr)[0] for p in q.split("...")]
    parts = [p for p in parts if p]
    if not parts or sum(len(p) for p in parts) < 3:
        return None
    hay, back = _squash(chunk_text, ocr)
    found = _find_parts(hay, parts, 0, len(hay))
    if found is None and "|" in q:
        found = _find_row_cells(q, chunk_text, hay, back, ocr)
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


def _find_row_cells(
    q: str, text: str, hay: str, back: list[int], ocr: bool = False
) -> tuple[int, int] | None:
    """A table-row quote that skipped cells ("Office: PNQ | Annual leave: 18" for a row that
    also has a "Governing policy" cell): every quoted cell must occur, in order, inside ONE
    source line, so cells of different rows can never be stitched into one quote."""
    cells = [_squash(c.strip(" \"'"), ocr)[0] for c in re.split(r"\||\.\.\.", q)]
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


def is_ocr(ev: Evidence) -> bool:
    """A scanned source read by OCR (format "scan" or an OCR step in the parser chain)."""
    return ev.doc.format == "scan" or "ocr:" in (ev.doc.parser_version or "")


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


def _date_numbers(iso: str) -> set[str]:
    """Number tokens of an ISO date as a claim may write it: 2026-12-01 -> {2026, 12, 1}."""
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", iso.strip())
    return {m[1], str(int(m[2])), str(int(m[3]))} if m else set()


def _premise(vc: VerifiedCitation) -> str:
    """NLI premise: the cited source line, cut around the quote when the line is long."""
    line = cited_line(vc)
    if len(line) <= NLI_PREMISE_CHARS:
        return line
    pos = max(0, line.find(vc.quote[:40]))
    lo = max(0, pos - NLI_PREMISE_CHARS // 3)
    return line[lo : lo + NLI_PREMISE_CHARS]


def verify(
    draft: AnswerDraft,
    mapping: dict[str, Evidence],
    question: str,
    *,
    subquestions: tuple[str, ...] = (),
    nli: NliScorer | None = None,
    contradiction_threshold: float = 0.8,
    negation_entailment: float = 0.5,
    context_dates: tuple[str, ...] = (),
) -> VerificationReport:
    """`context_dates`: ISO dates the model was GIVEN outside the quotes (the request's as-of
    date or period). A claim may restate them ("As of 2026-12-01, ...") without the number check
    failing (P7A); cited documents' effective dates are added per claim below."""
    rep = VerificationReport()
    question_numbers = numbers_in(question)
    allowed_numbers = set(question_numbers)
    for d in context_dates:
        allowed_numbers |= _date_numbers(d)
    pending: list[tuple[str, list[VerifiedCitation], bool, bool]] = []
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
            span = locate_quote(c.quote, ev.chunk.text, is_ocr(ev))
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
        reason = claim_form_problem(text, subquestions)
        if reason is None:
            supported = set().union(*(numbers_in(x) for x in support))
            for g in good:  # the cited block header shows its effective dates to the model
                for eff in (g.evidence.doc.effective_from, g.evidence.doc.effective_to):
                    supported |= _date_numbers(eff or "")
            bare = _without_titles(text, good)
            if numbers_in(bare) - supported - allowed_numbers:
                reason = "number_not_in_source_line"
            elif unit_mismatch(bare, support, question):
                reason = "unit_mismatch"
            elif entity_mismatch(question, bare, support + [c.evidence.doc.title for c in good]):
                reason = "entity_mismatch"
        if reason is not None:
            rep.dropped_claims += 1
            rep.failures.append(reason)
            continue
        # A claim applying a source RULE to a value from the question ("a purchase of INR
        # 3,00,000 is approved by the department head" over "Up to 5,00,000 | Approver: ...")
        # needs range reasoning NLI cannot do: the range is checked HERE, deterministically; a
        # value inside every stated bound makes an NLI contradiction non-decisive.
        idents = identifier_numbers(bare)
        q_vals = [(n, u) for n, u in number_units(bare)
                  if n in question_numbers and n not in supported and n not in idents]  # fmt: skip
        q_only = False
        if q_vals:
            verdict = range_check(q_vals, support)
            if verdict == "violates":
                rep.dropped_claims += 1
                rep.failures.append("range_mismatch")
                continue
            q_only = verdict == "within"
        pending.append((text, good, negation_flip(text, [g.quote for g in good]), q_only))
    labels: list[Any] = []
    if nli is not None and pending:
        pairs = [(" ".join(_premise(g) for g in good), text) for text, good, _, _ in pending]
        try:
            labels = nli.score(pairs)
            rep.nli_used = True
        except (MemoryError, OSError, RuntimeError, ValueError):
            labels = []  # NLI unavailable: deterministic result stands, labelled as such
    for i, (text, good, flip, q_only) in enumerate(pending):
        sc = labels[i] if labels else None
        if sc is not None:
            rep.nli_labels[sc.label] = rep.nli_labels.get(sc.label, 0) + 1
            if sc.contradiction >= contradiction_threshold and not q_only:
                rep.dropped_claims += 1
                rep.failures.append("nli_contradiction")
                continue
        if flip and (sc is None or sc.entailment < negation_entailment):
            rep.dropped_claims += 1
            rep.failures.append("negation_flip")
            continue
        rep.claims.append(VerifiedClaim(text, good, sc.label if sc is not None else ""))
    return rep
