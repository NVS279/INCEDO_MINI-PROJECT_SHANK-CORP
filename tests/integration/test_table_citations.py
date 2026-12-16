"""Phase 5 table citations through the API: SQL result citations (re-executed under current access)
and spreadsheet citations (cells/headers highlighted), plus Excel/PowerPoint correctness + authz."""

from __future__ import annotations

from typing import Any

import pytest
from tests.api_helpers import WEB, ask, client_for, make_services, new_conversation

from shank_assistant.citations.resolver import CitationResolver
from shank_assistant.ingestion.normalize import normalize
from shank_assistant.ingestion.parsers import parser_version

EMP, CFO, CHRO = "SCE-0057", "SCE-0271", "SCE-0411"


@pytest.fixture(scope="module")
def svc(ingested: Any, corpus_root: Any, business_db: Any) -> Any:
    return make_services(ingested, corpus_root, sql_db=business_db)


def _answer(events: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
    msg: dict[str, Any] = next(d for e, d in events if e == "answer")["message"]
    return msg


def test_sql_answer_carries_citation_and_view_reexecutes(svc: Any) -> None:
    c = client_for(svc, CFO)
    cid = new_conversation(c)
    msg = _answer(ask(c, cid, "How many expense claims were rejected?"))
    assert msg["status"] == "answered" and "[D1]" in msg["text"]
    cite = msg["sql_citations"][0]
    assert cite["source_type"] == "sql" and cite["datasets"] == ["expense_claims"]
    assert cite["snapshot_id"].startswith("BIZ-")
    r = c.get(f"/api/messages/{msg['message_id']}/sql-citations/1", headers=WEB)
    assert r.status_code == 200, r.text
    view = r.json()
    assert view["kind"] == "sql" and view["stale"] is False
    prov = dict(view["provenance"])
    assert prov["Snapshot"] == cite["snapshot_id"] and "named data grant" in prov["Access basis"]
    assert "?" in prov["Query"] and prov["Parameters"] == "Rejected"
    assert view["rows"][0]["cells"][0]["highlight"] is True
    assert str(view["rows"][0]["cells"][0]["value"]) in msg["text"]


def test_sql_citation_is_owner_scoped_and_reauthorized(svc: Any) -> None:
    c = client_for(svc, CHRO)
    cid = new_conversation(c)
    msg = _answer(ask(c, cid, "What is the total payroll by department?"))
    assert msg["sql_citations"], msg["text"]
    path = f"/api/messages/{msg['message_id']}/sql-citations/1"
    other = client_for(svc, EMP)
    assert other.get(path, headers=WEB).status_code == 404  # not the owner
    # Access revoked after the answer: history withdraws the message and the view is denied.
    original = svc.store.data_access
    svc.store.data_access = lambda u: set()
    try:
        assert c.get(path, headers=WEB).status_code == 404
        hist = c.get(f"/api/conversations/{cid}", headers=WEB).json()["messages"]
        assert hist[-1]["status"] == "withdrawn" and hist[-1]["sql_citations"] == []
    finally:
        svc.store.data_access = original


def test_self_scoped_user_gets_no_company_numbers(svc: Any) -> None:
    c = client_for(svc, EMP)
    cid = new_conversation(c)
    msg = _answer(ask(c, cid, "What is the total payroll for the Finance department?"))
    assert msg["sql_citations"] == []
    assert msg["status"] in ("refused", "answered", "partial")


# ---- spreadsheet + PowerPoint citation correctness (resolver) ------------------------------
@pytest.fixture(scope="module")
def resolver(ingested: Any, corpus_root: Any) -> CitationResolver:
    return CitationResolver(ingested.catalog, ingested.ingestor.parse_cache, corpus_root)


def _doc_blocks(ingested: Any, doc: Any) -> list[Any]:
    ext = "." + doc.file_relpath.rsplit(".", 1)[1]
    return normalize(ingested.ingestor.parse_cache.get(doc.sha256, parser_version(ext))).blocks


@pytest.mark.parametrize("doc_id", ["DOC-050", "DOC-101"])  # XLSX (sheet) and CSV
def test_spreadsheet_citation_highlights_cited_cells(
    ingested: Any, resolver: CitationResolver, doc_id: str
) -> None:
    doc = ingested.catalog.get_document(doc_id)
    block = next(b for b in _doc_blocks(ingested, doc) if b.kind == "table_row")
    cell = block.text.split(" | ")[0]  # "Header: value" of the first cell
    s = doc.normalized_text.index(cell, block.start)
    view = resolver.resolve(doc, (s, s + len(cell)), cell)
    assert view.viewer == "table" and view.table is not None
    t = view.table
    cited = [r for r in t["rows"] if r["highlight"]]
    assert [r["number"] for r in cited] == [block.locator["row"]]
    lit = [c for c in cited[0]["cells"] if c["highlight"]]
    assert len(lit) == 1 and cell.endswith(lit[0]["value"])
    assert t["header"][0] == cell.split(": ", 1)[0]
    prov = dict(t["provenance"])
    assert prov["Source version"].startswith("sha256 ") and prov["Document"] == doc_id
    if doc.format == "xlsx":
        assert (
            t["sheet"] == block.locator["sheet"] and prov["Cited"] == f"row {block.locator['row']}"
        )
        assert prov["Cells"] == f"A{block.locator['row']}"
    assert view.precision == "exact"


def test_whole_row_quote_highlights_all_cells(ingested: Any, resolver: CitationResolver) -> None:
    doc = ingested.catalog.get_document("DOC-050")
    block = next(b for b in _doc_blocks(ingested, doc) if b.kind == "table_row")
    view = resolver.resolve(
        doc, (block.start, block.end), doc.normalized_text[block.start : block.end]
    )
    assert view.table is not None
    row = next(r for r in view.table["rows"] if r["highlight"])
    assert all(c["highlight"] for c in row["cells"] if c["value"])


def test_pptx_citation_locates_slide_exactly(ingested: Any, resolver: CitationResolver) -> None:
    doc = ingested.catalog.get_document("DOC-109")
    block = next(
        b for b in _doc_blocks(ingested, doc) if b.locator.get("slide") and len(b.text) > 20
    )
    quote = block.text[:20]
    view = resolver.resolve(doc, (block.start, block.start + 20), quote)
    assert view.viewer == "text" and view.precision == "exact"
    assert f"Slide {block.locator['slide']}" in view.location and view.text_quote == quote


def test_spreadsheet_and_slide_citations_are_authorized(
    svc: Any, ingested: Any, corpus_root: Any
) -> None:
    """A stored citation to a confidential XLSX/CSV cannot be opened by a user without the ACL,
    even when the message id is known (store owner check + can_read re-check)."""
    c = client_for(svc, EMP)
    cid = new_conversation(c)
    events = ask(
        c, cid, "What is the list price of InsightHub Analytics in the regional price book?"
    )
    msg = _answer(events)
    assert all(ct["doc_id"] not in ("DOC-105", "DOC-101", "DOC-017") for ct in msg["citations"])
    # Forge: a citation entry pointing at a confidential spreadsheet in the user's own message.
    store = svc.store
    doc = ingested.catalog.get_document("DOC-105")
    payload = {
        "citations": [
            {"number": 1, "doc_id": "DOC-105", "title": doc.title, "owner": doc.owner,
             "version": "",
             "effective": "", "section": "", "quote": "x", "span": [0, 1]}
        ]
    }  # fmt: skip
    forged = store.add(EMP, cid, "assistant", "forged", "answered", payload)
    r = c.get(f"/api/messages/{forged.message_id}/citations/1", headers=WEB)
    assert r.status_code == 404
