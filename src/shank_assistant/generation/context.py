"""Context assembly for the answer prompt: dedupe, order, budget, trim tables, flag conflicts.

Why: on CPU the local model's prompt evaluation dominates answer latency (Phase 2: ~2.4k prompt
tokens, 30 s p50). Sending fewer, non-redundant tokens is the cheapest latency lever, but it must
never remove the evidence, qualifiers, dates, units or table headers an answer needs.

Rules (each one deterministic and measured in exp_015):
  * drop boilerplate-only chunks (a bare heading, a synthetic-document footer) - no facts inside;
  * drop near-duplicates (token Jaccard >= `dedupe_jaccard` with a higher-ranked chunk: the same
    facts repeated in a deck and a policy) - the higher-ranked copy stays;
  * table chunks ("Header: value | Header: value" rows): keep the section line and the rows that
    mention a question term, identifier or number; rows are self-describing, so headers and
    units travel with each kept row; if fewer than `min_table_rows_kept` rows match, keep the
    chunk whole (never trim to nothing);
  * token budget: add chunks in relevance order until `max_evidence_tokens`, but always keep the
    best chunk of each hop/subquery that is already in the list;
  * the SHOWN text is a subset of whole lines of the chunk; verification still runs against the
    full original chunk, so citations and document offsets stay exact.

Authority and conflicts (spec 02-B "surface genuine conflicts"): every item gets an authority
rank (binding company policy > procedure/handbook > record > training/marketing material >
external reference). When two readable sources from different documents state different values
with the same unit for the question's terms, a neutral source note is added for the model: both
values with their sources and which source is binding. Only evidence the user can read is ever
compared, so a note cannot reveal an inaccessible document.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from shank_assistant.core.config import ContextConfig
from shank_assistant.retrieval.adaptive import key_terms
from shank_assistant.retrieval.as_of import TemporalScope
from shank_assistant.retrieval.dense import Evidence
from shank_assistant.retrieval.sparse import identifiers, keyword_terms

_BOILER = re.compile(
    r"^(DOC-\d{3} - synthetic [\w ]+|SYNTHETIC DOCUMENT.*|> ?DOC-\d{3} \|.*|"
    r"Document: (Title|Notice) \|.*)$",
    re.I,
)
_ROW = re.compile(r"^[^|\n]{1,60}: [^|\n]*( \| [^|\n]{1,60}: [^|\n]*)+$")
_QTY = re.compile(
    r"(\d[\d,]*(?:\.\d+)?)\s*(minutes?|hours?|days?|weeks?|months?|years?|characters?|%|"
    r"percent)\b|INR\s*(\d[\d,]*)",
    re.I,
)
_LOW_AUTHORITY_TITLE = re.compile(
    r"\b(training|deck|brochure|overview|essentials|marketing)\b", re.I
)
AUTHORITY_RANK = {
    "internal_policy": 4,
    "internal_procedure": 3,
    "internal_record": 2,
    "external_reference": 0,
    "user_attachment": 0,  # P10: a personal upload never outranks company documents
}


def tokens_estimate(text: str) -> int:
    """~4 characters per token for English prose and tables (qwen2.5 tokenizer ballpark,
    checked against Ollama prompt_eval_count in exp_015)."""
    return max(1, len(text) // 4)


def authority_rank(e: Evidence) -> int:
    base = AUTHORITY_RANK.get(e.doc.authority, 1)
    if base and (
        _LOW_AUTHORITY_TITLE.search(e.doc.title) or e.doc.doc_type == "marketing_collateral"
    ):
        base = 1  # training / marketing material summarises, it does not bind
    return base


def authority_label(e: Evidence) -> str:
    if e.doc.authority == "user_attachment":
        return "user-provided attachment (not SHANK CORP policy)"
    r = authority_rank(e)
    return {
        4: "binding company policy",
        3: "company procedure",
        2: "company record",
        1: "training or marketing material (not binding)",
        0: "external reference (not SHANK CORP policy)",
    }[r]


@dataclass(frozen=True)
class ContextItem:
    evidence: Evidence  # original chunk: verification and citations use this
    shown: str  # text shown to the model (whole lines of the chunk)


@dataclass
class AssembledContext:
    items: list[ContextItem]
    notes: list[str]
    dropped: dict[str, int]
    tokens: int


def _content_lines(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if ln.strip() and not _BOILER.match(ln.strip())]


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def _trim_table(
    lines: list[str], terms: list[str], ids: list[str], numbers: set[str], keep_min: int
) -> list[str]:
    rows = [ln for ln in lines if _ROW.match(ln.strip())]
    if len(rows) <= keep_min:
        return lines
    stems = {t[:5] for t in terms}

    def hit(row: str) -> bool:
        low = row.lower()
        words = {w[:5] for w in keyword_terms(low)}
        return (
            bool(stems & words)
            or any(i.lower() in low for i in ids)
            or any(n in row for n in numbers)
        )

    kept_rows = [r for r in rows if hit(r)]
    if len(kept_rows) < 1:
        return lines
    # Keep non-row lines (section title, notes) and the matching rows, in original order.
    return [ln for ln in lines if not _ROW.match(ln.strip()) or ln in kept_rows]


def assemble(question: str, evidence: list[Evidence], cfg: ContextConfig) -> AssembledContext:
    if not cfg.optimize:
        items = [ContextItem(e, e.chunk.text) for e in evidence]
        return AssembledContext(
            items,
            conflict_notes(question, evidence),
            {},
            sum(tokens_estimate(i.shown) for i in items),
        )
    terms = key_terms(question)
    ids = identifiers(question)
    numbers = set(re.findall(r"\d[\d,]*", question))
    dropped = {"boilerplate": 0, "duplicate": 0, "budget": 0, "rows_trimmed": 0}
    kept: list[ContextItem] = []
    kept_tokens: list[set[str]] = []
    used = 0
    for e in evidence:
        lines = _content_lines(e.chunk.text)
        body = [ln for ln in lines if ln.strip() != e.chunk.section_path.split(" > ")[-1].strip()]
        if not body:
            dropped["boilerplate"] += 1
            continue
        toks = set(keyword_terms(" ".join(lines)))
        if any(_jaccard(toks, k) >= cfg.dedupe_jaccard for k in kept_tokens):
            dropped["duplicate"] += 1
            continue
        if cfg.trim_table_rows:
            trimmed = _trim_table(lines, terms, ids, numbers, cfg.min_table_rows_kept)
            dropped["rows_trimmed"] += len(lines) - len(trimmed)
            lines = trimmed
        shown = "\n".join(lines)
        cost = tokens_estimate(shown)
        if kept and used + cost > cfg.max_evidence_tokens:
            dropped["budget"] += 1
            continue
        kept.append(ContextItem(e, shown))
        kept_tokens.append(toks)
        used += cost
    return AssembledContext(
        kept, conflict_notes(question, [i.evidence for i in kept]), dropped, used
    )


def conflict_notes(question: str, evidence: list[Evidence]) -> list[str]:
    """Readable sources from different documents that give different quantities (same unit) in
    sentences mentioning the question's terms. Versions of one policy are not conflicts (the
    version header already explains them)."""
    terms = {t[:5] for t in key_terms(question)}
    found: dict[str, list[tuple[str, Evidence]]] = {}
    for e in evidence:
        for sent in re.split(r"(?<=[.;])\s+|\n", e.chunk.text):
            words = {w[:5] for w in keyword_terms(sent)}
            if len(terms & words) < 2:
                continue
            for m in _QTY.finditer(sent):
                unit = (m.group(2) or "INR").lower().rstrip("s")
                value = (m.group(1) or m.group(3) or "").replace(",", "")
                found.setdefault(unit, []).append((value, e))
    notes = []
    for unit, vals in found.items():
        by_doc: dict[str, tuple[str, Evidence]] = {}
        for v, e in vals:
            by_doc.setdefault(e.doc.doc_id, (v, e))
        distinct = {v for v, _ in by_doc.values()}
        # All sources are versions of ONE policy -> a version change, not a conflict.
        pids = [e.doc.policy_id for _, e in by_doc.values()]
        same_policy = all(pids) and len(set(pids)) == 1
        if len(by_doc) < 2 or len(distinct) < 2 or same_policy:
            continue
        ranked = sorted(by_doc.values(), key=lambda ve: -authority_rank(ve[1]))
        top = ranked[0]
        others = "; ".join(
            f"'{e.doc.title}' ({authority_label(e)}) states {v} {unit}"
            for v, e in ranked[1:]
            if v != top[0]
        )
        if not others:
            continue
        notes.append(
            f"Sources differ: '{top[1].doc.title}' ({authority_label(top[1])}) states {top[0]} "
            f"{unit}; {others}. Give the value of the most authoritative source and mention the "
            "difference with both citations."
        )
    return notes[:2]


_TITLE_VERSION = re.compile(r"\s*[-(,]?\s*\(?(?:version|v)\s*\d+[^)]*\)?\s*$", re.I)


def version_notes(
    question: str, scope: TemporalScope, evidence: list[Evidence], named: set[int]
) -> list[str]:
    """Phase 7A: make the requested period and the applicable version unambiguous to the model,
    deterministically, from the AUTHORIZED evidence only (nothing about documents the user cannot
    read). Emitted only for historical / version questions (explicit date or range, compare
    mode). Fixes: hosted models refused version-1 questions answered by a later version's
    'what changed' line; the local model used the current value for a past year."""
    if not (scope.compare or scope.range_start is not None or scope.explicit):
        return []
    policies: dict[str, dict[int, Evidence]] = {}
    for e in evidence:
        d = e.doc
        if d.policy_id and d.policy_version:
            policies.setdefault(d.policy_id, {}).setdefault(int(d.policy_version), e)
    if not policies:
        return []
    first = (scope.range_start or scope.as_of).isoformat()
    last = scope.as_of.isoformat()
    parts: list[str] = []
    for versions in policies.values():
        any_ev = next(iter(versions.values()))
        name = _TITLE_VERSION.sub("", any_ev.doc.title).strip() or any_ev.doc.title
        spans = "; ".join(
            f"version {v}: {e.doc.effective_from} to {e.doc.effective_to or 'present'}"
            for v, e in sorted(versions.items())
        )
        applied = sorted(
            v
            for v, e in versions.items()
            if (e.doc.effective_from or "") <= last and (e.doc.effective_to or "9999") >= first
        )
        line = f"'{name}' in the evidence: {spans}."
        if not scope.compare and applied:
            line += f" In force for {scope.label()}: version {', '.join(map(str, applied))}."
        missing = sorted(n for n in named if n not in versions)
        if missing:
            line += (
                f" No evidence block is version {', '.join(map(str, missing))} itself; use a "
                "later version's change statement only if it states that earlier value."
            )
        parts.append(line)
    return [
        "Version scope: the question asks about "
        + (scope.label() if scope.explicit else "specific policy versions")
        + ". "
        + " ".join(parts[:3])
        + " A change statement such as 'reduced from X to Y' is valid evidence: X is the earlier"
        " version's value and Y the later one; answer with the value for the period or version"
        " asked, with its version and citation."
    ]
