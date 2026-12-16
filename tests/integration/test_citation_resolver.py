"""Highlight precision rules: exact only when the region is the quote itself, never invented."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from shank_assistant.citations.resolver import CitationResolver
from shank_assistant.ingestion.normalize import normalize
from shank_assistant.ingestion.parse_cache import ParseCache
from shank_assistant.ingestion.parsers import parser_version


@pytest.fixture(scope="module")
def resolver(ingested: Any, corpus_root: Any) -> CitationResolver:
    return CitationResolver(ingested.catalog, ingested.ingestor.parse_cache, corpus_root)


def _blocks(ingested: Any, doc: Any) -> list[Any]:
    parsed = ingested.ingestor.parse_cache.get(doc.sha256, parser_version(".pdf"))
    return normalize(parsed).blocks


def _text_pdfs(ingested: Any) -> list[Any]:
    return [
        d
        for d in ingested.catalog.list_documents("published")
        if d.file_relpath.endswith(".pdf") and d.format == "pdf"
    ]


def test_partial_paragraph_quote_maps_to_exact_words(ingested: Any, resolver: Any) -> None:
    for doc in _text_pdfs(ingested):
        for b in _blocks(ingested, doc):
            words = b.text.split(" ")
            if b.kind == "paragraph" and len(words) > 12 and "\n" not in b.text:
                s = b.start + len(" ".join(words[:3])) + 1
                e = s + len(" ".join(words[3:9]))
                quote = doc.normalized_text[s:e]
                v = resolver.resolve(doc, (s, e), quote)
                assert v.viewer == "pdf_page" and v.precision == "exact", (doc.doc_id, quote)
                box = b.locator["bbox"]
                for hb in v.pages[0].boxes:  # inside the verified block, smaller than it
                    assert hb[0] >= box[0] - 2.5 and hb[2] <= box[2] + 2.5
                assert v.pages[0].boxes != [box]
                return
    pytest.skip("no multi-word single-line paragraph in fixture PDFs")


def test_partial_table_row_is_labelled_approximate(ingested: Any, resolver: Any) -> None:
    for doc in _text_pdfs(ingested):
        for b in _blocks(ingested, doc):
            if b.kind == "table_row" and b.locator.get("bbox") and len(b.text) > 30:
                whole = resolver.resolve(doc, (b.start, b.end), b.text)
                assert whole.precision == "exact"  # whole row quoted: its box is the quote
                part = resolver.resolve(doc, (b.start, b.start + 10), b.text[:10])
                assert part.precision == "approximate" and "contains" in part.precision_note
                assert part.pages[0].boxes == [b.locator["bbox"]]
                return
    pytest.skip("no table rows in fixture PDFs")


def test_text_formats_highlight_exact_span(ingested: Any, resolver: Any) -> None:
    doc = next(
        d for d in ingested.catalog.list_documents("published") if d.format in ("docx", "html")
    )
    text = doc.normalized_text
    s, e = 50, 90
    v = resolver.resolve(doc, (s, e), text[s:e])
    assert v.viewer == "text" and v.precision == "exact"
    assert v.text_before == text[:s] and v.text_after.startswith(text[e : e + 20])
    assert v.location  # paragraph / element / section label


def test_missing_parse_cache_falls_back_to_approximate(
    ingested: Any, corpus_root: Any, tmp_path: Path
) -> None:
    empty = CitationResolver(ingested.catalog, ParseCache(tmp_path, "none"), corpus_root)
    doc = _text_pdfs(ingested)[0]
    chunk = ingested.catalog.chunks_for(doc.doc_id)[0]
    s, e = chunk.char_start, chunk.char_start + 20
    v = empty.resolve(doc, (s, e), doc.normalized_text[s:e])
    assert v.precision == "approximate" or v.viewer == "text"


def test_span_must_match_stored_quote(ingested: Any, resolver: Any) -> None:
    doc = _text_pdfs(ingested)[0]
    with pytest.raises(ValueError):
        resolver.resolve(doc, (0, 10), "not the text")
    with pytest.raises(ValueError):
        resolver.resolve(doc, (10, 10_000_000), "x")
