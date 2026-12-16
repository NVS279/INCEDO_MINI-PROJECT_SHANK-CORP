"""Experiment workspaces are isolated from production, copy ACLs verbatim, enforce the same
retrieval security path, and refuse to build on drifted files."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from shank_assistant.core.config import ComponentConfig
from shank_assistant.core.errors import ValidationFailed
from shank_assistant.evaluation.workspace import list_workspaces, open_workspace
from shank_assistant.indexing.index_build import get_active
from shank_assistant.retrieval.as_of import parse_temporal
from shank_assistant.retrieval.dense import DenseRetriever

TODAY = date(2026, 12, 1)


def _settings(prod: Any, chunking: dict[str, Any]) -> Any:
    return prod.settings.model_copy(update={"chunking": ComponentConfig(**chunking)})


def test_workspace_is_isolated_and_secure(ingested: Any, corpus_root: Any) -> None:
    before = get_active(ingested.catalog)
    n_prod_chunks = sum(
        len(ingested.catalog.chunks_for(d.doc_id))
        for d in ingested.catalog.list_documents("published")
    )
    s = _settings(ingested, {"name": "fixed", "params": {"size": 120, "overlap": 12}})
    ws = open_workspace(ingested, s, root=corpus_root)
    try:
        assert ws.path.is_relative_to(ingested.settings.data_path / "experiments" / "ws")
        assert ws.manifest["chunker_version"].startswith("fixed-1.0:120/12")
        # Production untouched: same active index, same chunks.
        assert get_active(ingested.catalog) == before
        assert (
            sum(
                len(ingested.catalog.chunks_for(d.doc_id))
                for d in ingested.catalog.list_documents("published")
            )
            == n_prod_chunks
        )
        # ACL metadata copied verbatim, never re-derived.
        for d in ingested.catalog.list_documents("published"):
            w = ws.app.catalog.get_document(d.doc_id)
            assert w is not None and w.read_principals == d.read_principals
            assert w.deny_principals == d.deny_principals
        # The normal secure retriever runs on the workspace: L1 never sees restricted plans.
        r = DenseRetriever(
            ws.app.catalog,
            ws.app.embedder,
            ws.app.settings.qdrant_path,
            ws.app.settings.retrieval,
            keep_open=True,
        )
        try:
            q = "FY2026-27 strategic plan headcount target Project Kestrel"
            res = r.retrieve(
                q, ingested.directory.resolve("SCE-0057", TODAY), parse_temporal(q, TODAY), top_k=20
            )
            assert not {"DOC-175", "DOC-177"} & {e.doc.doc_id for e in res.evidence}
        finally:
            r.close()
    finally:
        ws.close()
    # Same configuration -> same workspace reused (no rebuild).
    again = open_workspace(ingested, s, root=corpus_root)
    again.close()
    assert again.key == ws.key and again.manifest["built_utc"] == ws.manifest["built_utc"]
    assert any(w["key"] == ws.key for w in list_workspaces(ingested.settings.data_path))


def test_workspace_refuses_drifted_file(ingested: Any, corpus_root: Any) -> None:
    doc = ingested.catalog.list_documents("published")[0]
    path = corpus_root / doc.file_relpath
    original = path.read_bytes()
    s = _settings(ingested, {"name": "fixed", "params": {"size": 130, "overlap": 13}})
    try:
        path.write_bytes(original + b"\n")
        with pytest.raises(ValidationFailed, match="file changed since ingestion"):
            open_workspace(ingested, s, root=corpus_root)
    finally:
        path.write_bytes(original)


def test_corpus_signature_changes_when_parser_version_changes(ingested: Any) -> None:
    """Same file bytes, new parser/OCR logic -> a different workspace (no stale parsed text)."""
    from dataclasses import replace

    from shank_assistant.evaluation.workspace import corpus_signature

    docs = ingested.catalog.list_documents("published")

    class _Cat:
        def __init__(self, ds: list[Any]) -> None:
            self.ds = ds

        def list_documents(self, _state: str) -> list[Any]:
            return self.ds

    base = corpus_signature(_Cat(docs))  # type: ignore[arg-type]
    bumped = [replace(docs[0], parser_version=f"{docs[0].parser_version}|ocr-x"), *docs[1:]]
    assert corpus_signature(_Cat(bumped)) != base  # type: ignore[arg-type]
    assert corpus_signature(_Cat(docs)) == base  # type: ignore[arg-type]
