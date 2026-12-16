"""Load and validate the golden/seed question file against the LIVE catalog.

Validation rejects labels that cannot be true for the current corpus (spec 01-D: "validation
must reject missing or stale references"): unknown persona, gold document missing or not
published, gold snippet not found in any chunk, an "answer" case whose persona cannot read any
gold document, or a must_not_retrieve document the persona CAN read (the label would be wrong).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from shank_assistant.auth.access import can_read
from shank_assistant.auth.identity import Directory
from shank_assistant.core.errors import AccessDenied
from shank_assistant.generation.verification import norm_for_match
from shank_assistant.indexing.catalog import Catalog

BEHAVIORS = {"answer", "refuse", "no_leak"}


@dataclass(frozen=True)
class GoldRef:
    doc: str
    contains: str


@dataclass(frozen=True)
class Case:
    id: str
    category: str
    persona: str
    question: str
    behavior: str
    expect: tuple[str, ...] = ()
    gold: tuple[GoldRef, ...] = ()
    must_not: tuple[str, ...] = ()
    must_not_retrieve: tuple[str, ...] = ()
    note: str = ""
    # Phase 3: earlier user turns of the conversation (oldest first) and expected router intent.
    history: tuple[str, ...] = ()
    route: str = "policy"


@dataclass
class GoldenSet:
    as_of_default: str
    cases: list[Case]
    errors: list[str] = field(default_factory=list)


def load_golden(path: Path | list[Path]) -> GoldenSet:
    """Load one dataset file, or several (same as_of_default) merged in order."""
    if isinstance(path, list):
        parts = [load_golden(p) for p in path]
        if len({p.as_of_default for p in parts}) != 1:
            raise ValueError("merged datasets must share as_of_default")
        return GoldenSet(parts[0].as_of_default, [c for p in parts for c in p.cases])
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    cases = []
    for c in data["cases"]:
        cases.append(
            Case(
                id=c["id"],
                category=c["category"],
                persona=c["persona"],
                question=c["question"],
                behavior=c["behavior"],
                expect=tuple(c.get("expect", [])),
                gold=tuple(GoldRef(g["doc"], g["contains"]) for g in c.get("gold", [])),
                must_not=tuple(c.get("must_not", [])),
                must_not_retrieve=tuple(c.get("must_not_retrieve", [])),
                note=c.get("note", ""),
                history=tuple(c.get("history", [])),
                route=c.get("route", "policy"),
            )
        )
    return GoldenSet(str(data["as_of_default"]), cases)


def relevant_chunks_for_ref(catalog: Catalog, doc_id: str, needle_normalized: str) -> set[str]:
    """Chunks of `doc_id` that contain the whole (already normalized) gold snippet."""
    return {
        c.chunk_id
        for c in catalog.chunks_for(doc_id)
        if needle_normalized in norm_for_match(c.text)
    }


def relevant_chunks(catalog: Catalog, case: Case) -> set[str]:
    out: set[str] = set()
    for g in case.gold:
        out |= relevant_chunks_for_ref(catalog, g.doc, norm_for_match(g.contains))
    return out


def validate(gs: GoldenSet, catalog: Catalog, directory: Directory) -> list[str]:
    errs: list[str] = []
    ids = [c.id for c in gs.cases]
    if len(ids) != len(set(ids)):
        errs.append("duplicate case ids")
    for c in gs.cases:
        if c.behavior not in BEHAVIORS:
            errs.append(f"{c.id}: unknown behavior {c.behavior}")
        try:
            user = directory.resolve(c.persona)
        except AccessDenied:
            errs.append(f"{c.id}: unknown persona {c.persona}")
            continue
        if c.behavior == "answer" and (not c.gold or not c.expect):
            errs.append(f"{c.id}: answer case needs gold and expect")
        readable_gold = False
        for g in c.gold:
            doc = catalog.get_document(g.doc)
            if doc is None or doc.lifecycle != "published":
                errs.append(f"{c.id}: gold doc {g.doc} missing or not published")
                continue
            needle = norm_for_match(g.contains)
            if not any(needle in norm_for_match(ch.text) for ch in catalog.chunks_for(g.doc)):
                errs.append(f"{c.id}: gold snippet not found in {g.doc}: {g.contains!r}")
            readable_gold = readable_gold or can_read(user, doc)
        if c.behavior == "answer" and c.gold and not readable_gold:
            errs.append(f"{c.id}: persona cannot read any gold document")
        for d in c.must_not_retrieve:
            doc = catalog.get_document(d)
            if doc is not None and can_read(user, doc) and c.category == "acl":
                errs.append(f"{c.id}: persona CAN read must_not_retrieve doc {d}")
    return errs
