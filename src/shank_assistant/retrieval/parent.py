"""Parent expansion for parent-child chunks: small children are retrieved, the enclosing section
(the parent) is returned only when needed, and only after the SAME checks as retrieval.

Why re-check: the parent is a different (larger) span than what was scored. Between retrieval
and expansion the document may have been withdrawn, re-versioned or had its ACL tightened, so
expansion re-reads the authoritative catalog row and re-applies `can_read` and the effective-date
window. A failed check returns the child unchanged and is counted - never a silent widening.

"Needed" is deterministic (no LLM): a parent is expanded when at least `min_siblings` of its
children are in the top-k (the answer evidently lives in that section; "auto-merging").
The expanded text is an exact slice of `normalized_text`, so citations remain verifiable.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from datetime import date

from shank_assistant.auth.access import can_read
from shank_assistant.auth.identity import UserContext
from shank_assistant.indexing.catalog import Catalog, DocumentRecord
from shank_assistant.retrieval.as_of import TemporalScope
from shank_assistant.retrieval.dense import Evidence


@dataclass(frozen=True)
class ExpansionReport:
    expanded: int
    refused: int  # parent wanted but access/version re-check failed -> child kept


def _in_scope(doc: DocumentRecord, scope: TemporalScope) -> bool:
    """Same effective-date rule as `dense.version_filter`, evaluated on the catalog row."""
    as_of = scope.as_of.isoformat()
    if doc.effective_from and doc.effective_from > as_of:
        return False
    if scope.compare or not doc.effective_to:
        return True
    first: date = scope.range_start or scope.as_of
    return doc.effective_to >= first.isoformat()


def _parent_key(ev: Evidence) -> tuple[str, str] | None:
    p = ev.chunk.locator.get("parent")
    return (ev.doc.doc_id, str(p["id"])) if isinstance(p, dict) and "id" in p else None


def expand_parents(
    evidence: list[Evidence],
    user: UserContext,
    catalog: Catalog,
    scope: TemporalScope,
    min_siblings: int = 2,
) -> tuple[list[Evidence], ExpansionReport]:
    """Replace qualifying children by their parent span (one evidence item per parent, at the
    best-ranked child's position). Non parent-child evidence passes through unchanged."""
    counts = Counter(k for k in map(_parent_key, evidence) if k is not None)
    out: list[Evidence] = []
    seen: set[tuple[str, str]] = set()
    expanded = refused = 0
    for ev in evidence:
        key = _parent_key(ev)
        if key is None:
            out.append(ev)
            continue
        if key in seen:
            continue  # sibling already merged into its parent
        if counts[key] < min_siblings:
            out.append(ev)
            continue
        doc = catalog.get_document(ev.doc.doc_id)  # authoritative, fresh row
        parent = ev.chunk.locator["parent"]
        start, end = int(parent["start"]), int(parent["end"])
        text = (doc.normalized_text or "") if doc is not None else ""
        if doc is None or not can_read(user, doc) or not _in_scope(doc, scope) or end > len(text):
            refused += 1
            out.append(ev)
            continue
        seen.add(key)
        chunk = replace(
            ev.chunk,
            text=text[start:end],
            char_start=start,
            char_end=end,
            locator={**ev.chunk.locator, "expanded_from": ev.chunk.chunk_id},
        )
        out.append(Evidence(chunk, doc, ev.score, ev.rank))
        expanded += 1
    ranked = [Evidence(e.chunk, e.doc, e.score, i + 1) for i, e in enumerate(out)]
    return ranked, ExpansionReport(expanded, refused)
