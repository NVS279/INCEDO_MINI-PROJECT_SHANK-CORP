"""Phase 3 context assembly, fusion and evidence-coverage helpers (pure functions)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from shank_assistant.core.config import ContextConfig
from shank_assistant.generation.context import assemble, authority_rank, conflict_notes
from shank_assistant.retrieval.adaptive import _merge, coverage, key_terms
from shank_assistant.retrieval.dense import Evidence
from shank_assistant.retrieval.fusion import minmax, ordered, rrf, weighted


def test_rrf_rewards_agreement_and_is_deterministic() -> None:
    s = rrf([["a", "b", "c"], ["b", "a", "d"]], k=60)
    assert ordered(s)[:2] in (["a", "b"], ["b", "a"]) and s["a"] == s["b"]
    assert ordered(s)[-1] in {"c", "d"}
    with pytest.raises(ValueError):
        rrf([["a"]], k=0)


def test_weighted_fusion_bounds_and_normalisation() -> None:
    assert minmax({"x": 3.0, "y": 3.0}) == {"x": 1.0, "y": 1.0}
    w = weighted({"a": 0.9, "b": 0.1}, {"b": 12.0, "c": 3.0}, 0.5)
    assert ordered(w)[0] in {"a", "b"} and set(w) == {"a", "b", "c"}
    assert weighted({"a": 1.0}, {}, 1.0) == {"a": 1.0}
    with pytest.raises(ValueError):
        weighted({}, {}, 1.5)


def test_key_terms_ignore_generic_words_and_dates() -> None:
    assert key_terms("How many days of sick leave does an employee get in FY2026?") == [
        "sick",
        "leave",
    ]


class _Doc:
    def __init__(self, doc_id: str, title: str, authority: str, policy_id: str = "") -> None:
        self.doc_id, self.title, self.authority, self.policy_id = (
            doc_id,
            title,
            authority,
            policy_id,
        )
        self.doc_type = "policy"
        self.classification = "internal"


class _Chunk:
    def __init__(self, cid: str, text: str, section: str = "Doc > Section") -> None:
        self.chunk_id, self.text, self.section_path = cid, text, section


def _ev(cid: str, text: str, doc: Any, section: str = "Doc > Section") -> Evidence:
    return Evidence(_Chunk(cid, text, section), doc, 1.0, 1)  # type: ignore[arg-type]


POLICY = _Doc("DOC-A", "Information Security Policy", "internal_policy", "POL-IS")
DECK = _Doc("DOC-B", "Security Awareness Training Deck", "internal_procedure")


def test_authority_rank_demotes_training_material() -> None:
    assert authority_rank(_ev("1", "x", POLICY)) > authority_rank(_ev("2", "x", DECK))


def test_conflict_note_names_binding_source() -> None:
    ev = [
        _ev("1", "A lost laptop must be reported within 2 hours of discovery.", POLICY),
        _ev("2", "Report a lost laptop within 4 hours.", DECK),
    ]
    notes = conflict_notes("How quickly must a lost laptop be reported?", ev)
    assert len(notes) == 1 and "Information Security Policy" in notes[0]
    assert notes[0].index("2 hour") < notes[0].index("4 hour")


def test_versions_of_one_policy_are_not_conflicts() -> None:
    v2 = _Doc("DOC-C", "Information Security Policy v2", "internal_policy", "POL-IS")
    ev = [
        _ev("1", "A lost laptop must be reported within 2 hours.", POLICY),
        _ev("2", "A lost laptop must be reported within 1 hours.", v2),
    ]
    assert conflict_notes("lost laptop reported", ev) == []


def test_assemble_drops_boilerplate_and_duplicates_but_keeps_best() -> None:
    cfg = ContextConfig(optimize=True, max_evidence_tokens=1800)
    ev = [
        _ev("1", "Sick leave is 12 days per fiscal year for all employees.", POLICY),
        _ev("2", "Section", POLICY, section="Doc > Section"),
        _ev("3", "Sick leave is 12 days per fiscal year for all employees.", DECK),
    ]
    ctx = assemble("How many sick leave days?", ev, cfg)
    assert [i.evidence.chunk.chunk_id for i in ctx.items] == ["1"]
    assert ctx.dropped["boilerplate"] == 1 and ctx.dropped["duplicate"] == 1


def test_assemble_trims_table_rows_but_keeps_headers_in_rows() -> None:
    rows = "\n".join(
        f"Grade: L{i} | Card limit: INR {i}0,000 | Reconcile: 10 days" for i in range(1, 6)
    )
    cfg = ContextConfig(optimize=True, trim_table_rows=True, min_table_rows_kept=3)
    ctx = assemble(
        "What is the corporate card limit for L4?", [_ev("1", "Limits\n" + rows, POLICY)], cfg
    )
    shown = ctx.items[0].shown
    assert "Grade: L4 | Card limit: INR 40,000" in shown and "Limits" in shown
    assert shown in ctx.items[0].evidence.chunk.text or all(
        ln in ctx.items[0].evidence.chunk.text for ln in shown.splitlines()
    )


def test_assemble_respects_token_budget_but_never_empties() -> None:
    long = "word " * 4000
    ev = [_ev("1", "per diem " + long, POLICY), _ev("2", "per diem rate table " + long, DECK)]
    ctx = assemble("per diem", ev, ContextConfig(optimize=True, max_evidence_tokens=200))
    assert len(ctx.items) == 1 and ctx.dropped["budget"] == 1


def test_coverage_and_round_robin_merge() -> None:
    a = [_ev("a1", "sick leave 12 days", POLICY), _ev("a2", "x", POLICY)]
    b = [_ev("b1", "casual leave 8 days", DECK)]
    merged = _merge([a, b], cap=3)
    assert [e.chunk.chunk_id for e in merged] == ["a1", "b1", "a2"]
    assert [e.rank for e in merged] == [1, 2, 3]
    cov, missing = coverage("sick leave and casual leave for PRJ-001", merged)
    assert "prj-001" in missing and 0 < cov < 1
    assert replace(merged[0], rank=9).rank == 9
