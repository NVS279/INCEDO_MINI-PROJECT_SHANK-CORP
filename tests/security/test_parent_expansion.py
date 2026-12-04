"""Parent expansion never widens access: it re-checks the catalog row (ACL, lifecycle, version)
and only returns an exact slice of the authorized document's text."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any, cast

from shank_assistant.auth.identity import UserContext
from shank_assistant.indexing.catalog import Catalog, ChunkRecord, DocumentRecord
from shank_assistant.retrieval.as_of import TemporalScope
from shank_assistant.retrieval.dense import Evidence
from shank_assistant.retrieval.parent import expand_parents

TEXT = "# Policy\n\nIntro sentence. Child one text. Child two text. Tail."
DOC = DocumentRecord(
    doc_id="D1",
    title="t",
    owner="hr",
    doc_type="policy",
    source_type="python",
    format="md",
    classification="internal",
    access_scope="company",
    read_principals=("all_employees",),
    authority="policy",
    lifecycle="published",
    file_relpath="x",
    sha256="0",
    size_bytes=1,
    synthetic=True,
    provenance="test",
    uploaded_by="SCE-0001",
    policy_id="POL-1",
    effective_from="2026-01-01",
    effective_to=None,
    normalized_text=TEXT,
)
USER = UserContext(
    "SCE-0057",
    "n",
    "hr",
    "L1",
    "TM",
    "HYD",
    "IN",
    (),
    frozenset({"authenticated", "all_employees"}),
)
SCOPE = TemporalScope(date(2026, 12, 1), explicit=False, compare=False)


class FakeCatalog:
    def __init__(self, doc: DocumentRecord | None) -> None:
        self.doc = doc

    def get_document(self, doc_id: str) -> DocumentRecord | None:
        return self.doc


def _child(n: int, start: int, end: int, parent: str = "D1#p000") -> Evidence:
    loc: dict[str, Any] = {"parent": {"id": parent, "start": 0, "end": len(TEXT)}}
    ch = ChunkRecord(f"c{n}", "D1", n, TEXT[start:end], "Policy", loc, start, end, 3, "h", "pc")
    return Evidence(ch, DOC, 0.9 - n / 10, n + 1)


def _run(doc: DocumentRecord | None, ev: list[Evidence]) -> tuple[list[Evidence], Any]:
    return expand_parents(ev, USER, cast(Catalog, FakeCatalog(doc)), SCOPE)


def test_siblings_merge_into_one_exact_parent_slice() -> None:
    out, rep = _run(DOC, [_child(0, 26, 42), _child(1, 43, 58)])
    assert rep.expanded == 1 and len(out) == 1
    assert out[0].chunk.text == TEXT and out[0].chunk.locator["expanded_from"] == "c0"


def test_single_child_is_not_expanded() -> None:
    out, rep = _run(DOC, [_child(0, 26, 42), _child(1, 43, 58, parent="D1#p001")])
    assert rep.expanded == 0 and [e.chunk.chunk_id for e in out] == ["c0", "c1"]


def test_revoked_access_keeps_child() -> None:
    revoked = replace(DOC, read_principals=("dept_head:hr",))
    out, rep = _run(revoked, [_child(0, 26, 42), _child(1, 43, 58)])
    assert rep.refused >= 1 and all(e.chunk.text != TEXT for e in out)


def test_withdrawn_or_out_of_version_keeps_child() -> None:
    for doc in (
        replace(DOC, lifecycle="withdrawn"),
        replace(DOC, effective_to="2026-06-30"),
        replace(DOC, effective_from="2027-04-01"),
        None,
    ):
        out, rep = _run(doc, [_child(0, 26, 42), _child(1, 43, 58)])
        assert rep.expanded == 0 and all(e.chunk.text != TEXT for e in out)


def test_fiscal_year_range_allows_version_ending_inside_range() -> None:
    ended = replace(DOC, effective_to="2026-06-30")
    fy = TemporalScope(
        date(2027, 3, 31), explicit=True, compare=False, range_start=date(2026, 4, 1)
    )
    out, rep = expand_parents(
        [_child(0, 26, 42), _child(1, 43, 58)], USER, cast(Catalog, FakeCatalog(ended)), fy
    )
    assert rep.expanded == 1 and out[0].chunk.text == TEXT
