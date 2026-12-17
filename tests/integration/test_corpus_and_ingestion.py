"""Corpus build + authorized ingestion + index + retrieval on real SQLite/Qdrant (temp dirs)."""

from __future__ import annotations

import csv
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from shank_assistant.corpus.build import build_corpus
from shank_assistant.indexing.index_build import build_and_activate, get_active
from shank_assistant.ingestion.pipeline import default_uploader
from shank_assistant.retrieval.as_of import parse_temporal
from shank_assistant.retrieval.dense import DenseRetriever

pytestmark = pytest.mark.integration
TODAY = date(2026, 12, 1)


def _rows(root: Path) -> list[dict[str, str]]:
    with open(root / "metadata.csv", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def test_corpus_has_20_items_all_formats_and_is_deterministic(
    corpus_root: Path, generated_dir: Path, tmp_path: Path
) -> None:
    rows = _rows(corpus_root)
    assert len(rows) == 20
    assert {r["format"] for r in rows} == {
        "pdf",
        "docx",
        "xlsx",
        "csv",
        "pptx",
        "html",
        "scan",
        "text",
    }
    assert {r["classification"] for r in rows} == {
        "public",
        "internal",
        "confidential",
        "restricted",
    }
    assert any(r["supersedes"] for r in rows)  # at least one version pair
    again = build_corpus(
        "P1",
        out_root=tmp_path / "data" / "raw",
        metadata_path=tmp_path / "metadata.csv",
        generated_dir=generated_dir,
        rel_root=tmp_path,
    )
    assert again.errors == []
    assert {r["doc_id"]: r["sha256"] for r in again.rows} == {
        r["doc_id"]: r["sha256"] for r in rows
    }


def test_all_items_published_with_audit_chain(ingested: Any) -> None:
    statuses = {r.doc_id: r.status for r in ingested.ingest_results}
    assert len(statuses) == 20
    ocr_missing = {
        d
        for d, r in ((r.doc_id, r) for r in ingested.ingest_results)
        if r.reason == "ocr_unavailable"
    }
    assert all(s == "published" for d, s in statuses.items() if d not in ocr_missing)
    ok, n = ingested.audit.verify_chain()
    assert ok and n > 40
    approvals = ingested.catalog.approvals_for("DOC-168")  # joint Admin + Finance policy
    assert {scope for _, scope, _ in approvals} == {"admin", "finance"}


def test_scans_are_ocrd_with_confidence(ingested: Any) -> None:
    res = {r.doc_id: r for r in ingested.ingest_results}
    if res["DOC-088"].reason == "ocr_unavailable":
        pytest.skip("OCR model not fetched (tasks.py fetch-models)")
    assert res["DOC-088"].ocr_mean_confidence is not None
    # Tesseract confidences are lower-calibrated than RapidOCR's (which reported 0.95+ while
    # wrong, docs/experiments/ocr_quality.json); the gate is the configured quarantine threshold
    # plus the exact facts below.
    assert res["DOC-088"].ocr_mean_confidence >= ingested.settings.ingestion.ocr_min_confidence
    text = " ".join(c.text for c in ingested.catalog.chunks_for("DOC-088"))
    assert "3,500" in text and "2025-04-01" in text


def test_reingest_is_idempotent(ingested: Any) -> None:
    before = get_active(ingested.catalog)
    row = next(r for r in ingested.metadata_rows if r["doc_id"] == "DOC-085")
    uploader = ingested.directory.resolve(default_uploader(ingested.directory, "finance"))
    assert ingested.ingestor.ingest_item(uploader, row).status == "unchanged"
    active, built = build_and_activate(
        ingested.catalog, ingested.embedder, ingested.settings.qdrant_path
    )
    assert not built and active == before


def test_same_bytes_with_changed_governed_metadata_is_not_unchanged(ingested: Any) -> None:
    """P5 hardening: DOC-168 kept a stale `supersedes` because unchanged bytes short-circuited
    ingestion. A metadata-only change (here: classification) must reach the catalog with fresh
    approvals and an audit event naming the changed FIELDS; restoring it does the same."""
    row = next(r for r in ingested.metadata_rows if r["doc_id"] == "DOC-085")
    uploader = ingested.directory.resolve(default_uploader(ingested.directory, "finance"))
    changed = {**row, "classification": "confidential"}
    try:
        res = ingested.ingestor.ingest_item(uploader, changed)
        assert res.status == "published"
        assert ingested.catalog.get_document("DOC-085").classification == "confidential"
        events = [
            e for e in ingested.audit.events("kb_ingest") if e["outcome"] == "metadata_changed"
        ]
        assert events and json.loads(events[-1]["detail"])["fields"] == ["classification"]
    finally:
        assert ingested.ingestor.ingest_item(uploader, row).status == "published"
    assert ingested.catalog.get_document("DOC-085").classification == row["classification"]
    assert ingested.ingestor.ingest_item(uploader, row).status == "unchanged"


def _retrieve(app: Any, who: str, q: str, k: int = 5) -> list[str]:
    r = DenseRetriever(
        app.catalog, app.embedder, app.settings.qdrant_path, app.settings.retrieval, app.audit
    )
    res = r.retrieve(q, app.directory.resolve(who, TODAY), parse_temporal(q, TODAY), top_k=k)
    return [e.doc.doc_id for e in res.evidence]


def test_retrieval_respects_acl_across_roles(ingested: Any) -> None:
    q = "FY2026-27 strategic plan headcount target Project Kestrel"
    assert not {"DOC-175", "DOC-177"} & set(_retrieve(ingested, "SCE-0057", q, 20))  # L1
    assert not {"DOC-175", "DOC-177"} & set(_retrieve(ingested, "SCE-0151", q, 20))  # Ops head
    assert not {"DOC-175", "DOC-177"} & set(_retrieve(ingested, "SCE-0008", q, 20))  # sysadmin
    assert "DOC-175" in _retrieve(ingested, "SCE-0496", q, 20)  # CEO (named grant)
    assert "DOC-177" not in _retrieve(ingested, "SCE-0271", q, 20)  # CFO: 175 yes, 177 no
    leave = "Om Bose earned leave taken balance"
    assert not {"DOC-122", "DOC-124"} & set(_retrieve(ingested, "SCE-0026", leave, 20))
    assert {"DOC-122", "DOC-124"} & set(_retrieve(ingested, "SCE-0411", leave, 20))


def test_retrieval_selects_version_by_date(ingested: Any) -> None:
    if not ingested.catalog.chunks_for("DOC-088"):
        pytest.skip("OCR model not fetched")
    old = _retrieve(ingested, "SCE-0057", "domestic per diem L3 on 1 June 2025", 20)
    assert "DOC-088" in old and "DOC-085" not in old
    new = _retrieve(ingested, "SCE-0057", "domestic per diem L3", 20)
    assert "DOC-085" in new and "DOC-088" not in new
    before_v2 = _retrieve(ingested, "SCE-0057", "As of 2026-08-01 competitive quotations", 20)
    assert "DOC-168" not in before_v2  # procurement v2 not yet effective


def test_stale_index_payload_is_reauthorized_against_catalog(ingested: Any) -> None:
    """Retire a doc in the catalog WITHOUT re-indexing: retrieval must still drop it."""
    ingested.catalog.set_lifecycle("DOC-161", "retired", "test")
    try:
        assert "DOC-161" not in _retrieve(ingested, "SCE-0057", "fire alarm assembly point", 20)
        drops = ingested.audit.events("retrieval_reauth_drop")
        assert any(e["target"].startswith("DOC-161") for e in drops)
    finally:
        ingested.catalog.set_lifecycle("DOC-161", "published")
