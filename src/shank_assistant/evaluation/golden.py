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
# Phase 5 primary dataset: eight primary categories, three splits (spec 03-D distribution).
P5_CATEGORIES = (
    "single_doc",
    "multi_hop",
    "sql",
    "version_conflict",
    "unanswerable",
    "acl",
    "conversational",
    "mixed",
)
SPLITS = ("dev", "test", "confirm")
SQL_STATUSES = {"answered", "empty", "denied", "partial_denied", "unsupported"}


@dataclass(frozen=True)
class GoldRef:
    doc: str
    contains: str
    # POST-HOC adjudicated equivalents (adjudication_p5_posthoc.yaml): (doc, snippet) pairs that
    # also satisfy this reference. Empty in every independently written label set.
    alternatives: tuple[tuple[str, str], ...] = ()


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
    # Phase 5 fields (optional for the older dev files; required in golden_p5.yaml).
    split: str = ""
    family: str = ""
    difficulty: str = ""
    provenance: str = ""  # "new" | "reused"
    reuse_of: str = ""  # original case id when reused (original label kept in its own file)
    verification_status: str = ""  # "assistant_validated" (never claims human approval)
    sql_status: str = ""  # expected SQL route status for sql/mixed cases
    sql_datasets: tuple[str, ...] = ()
    # Errata v1.2: unit required next to a numeric expect value (expect value -> unit).
    expect_units: tuple[tuple[str, str], ...] = ()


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
                gold=tuple(
                    GoldRef(
                        g["doc"],
                        g["contains"],
                        tuple((a["doc"], a["contains"]) for a in g.get("alternatives", [])),
                    )
                    for g in c.get("gold", [])
                ),
                must_not=tuple(c.get("must_not", [])),
                must_not_retrieve=tuple(c.get("must_not_retrieve", [])),
                note=c.get("note", ""),
                history=tuple(c.get("history", [])),
                route=c.get("route", "policy"),
                split=c.get("split", ""),
                family=c.get("family", ""),
                difficulty=c.get("difficulty", ""),
                provenance=c.get("provenance", ""),
                reuse_of=c.get("reuse_of", ""),
                verification_status=c.get("verification_status", ""),
                sql_status=(c.get("sql") or {}).get("status", ""),
                sql_datasets=tuple((c.get("sql") or {}).get("datasets", [])),
                expect_units=tuple(
                    (str(k), str(v)) for k, v in (c.get("expect_units") or {}).items()
                ),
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
        # SQL answers are grounded in the business database, not in documents.
        needs_gold = c.category != "sql"
        if c.behavior == "answer" and ((needs_gold and not c.gold) or not c.expect):
            errs.append(f"{c.id}: answer case needs gold and expect")
        if c.category in ("sql", "mixed") and c.sql_status not in SQL_STATUSES:
            errs.append(f"{c.id}: sql/mixed case needs sql.status in {sorted(SQL_STATUSES)}")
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


def split_integrity(gs: GoldenSet, plan: dict[str, dict[str, int]]) -> list[str]:
    """Held-out integrity of the Phase 5 primary set.

    - every case has a known category, split and family;
    - reused (previously exposed) cases appear only in the dev split;
    - a family (policy / document cluster / dataset) belongs to exactly one split, so held-out
      questions never share evidence families with dev questions;
    - category x split counts equal the frozen plan; (persona, history, question) is unique.
    """
    errs: list[str] = []
    fam_split: dict[str, set[str]] = {}
    counts: dict[str, dict[str, int]] = {}
    questions: set[str] = set()
    for c in gs.cases:
        if c.category not in P5_CATEGORIES:
            errs.append(f"{c.id}: category {c.category} not a primary P5 category")
        if c.split not in SPLITS:
            errs.append(f"{c.id}: unknown split {c.split!r}")
        if not c.family:
            errs.append(f"{c.id}: missing family")
        if c.provenance not in ("new", "reused"):
            errs.append(f"{c.id}: provenance must be new or reused")
        if c.provenance == "reused" and (c.split != "dev" or not c.reuse_of):
            errs.append(f"{c.id}: reused cases must be dev-only and name reuse_of")
        if c.verification_status != "assistant_validated":
            errs.append(f"{c.id}: verification_status must be assistant_validated")
        # ACL pairs deliberately ask the same question as different personas.
        q = " | ".join([c.persona, *c.history, " ".join(c.question.lower().split())])
        if q in questions:
            errs.append(f"{c.id}: duplicate question (same persona, history and text)")
        questions.add(q)
        for fam in c.family.split("+"):
            fam_split.setdefault(fam, set()).add(c.split)
        counts.setdefault(c.category, {}).setdefault(c.split, 0)
        counts[c.category][c.split] += 1
    errs += [
        f"family {f} spans splits {sorted(s)}" for f, s in sorted(fam_split.items()) if len(s) > 1
    ]
    for cat, per in plan.items():
        for split, n in per.items():
            got = counts.get(cat, {}).get(split, 0)
            if got != n:
                errs.append(f"{cat}/{split}: {got} cases, plan {n}")
    return errs
