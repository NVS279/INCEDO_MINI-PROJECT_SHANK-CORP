"""Phase 2 building blocks: evidence metrics, embedder catalogue, truncation guard, parse cache."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from shank_assistant.core.config import embedder_catalogue, load_settings
from shank_assistant.core.errors import ConfigError, ValidationFailed
from shank_assistant.evaluation.metrics import evidence_metrics, satisfied_refs
from shank_assistant.ingestion.models import Block, ParsedDocument
from shank_assistant.ingestion.parse_cache import ParseCache


def test_evidence_needs_the_snippet_not_just_the_document() -> None:
    gold = [("D1", "within 30 days"), ("D2", "inr 4,000")]
    retrieved = [
        ("D1", "the policy covers travel"),
        ("D1", "claims within 30 days of"),
        ("D3", "inr 4,000"),
        ("D2", "rate is inr 4,000 per day"),
    ]
    sat = satisfied_refs(retrieved, gold)
    assert sat == [set(), {0}, set(), {1}]  # same doc without snippet / other doc: no credit
    m = evidence_metrics(sat, len(gold), (1, 5))
    assert m["rr"] == 0.5 and m["recall@1"] == 0 and m["recall@5"] == 1.0 and m["hit@1"] == 0
    ideal = 1 + 1 / math.log2(3)
    assert m["ndcg@5"] == pytest.approx((1 / math.log2(3) + 1 / math.log2(5)) / ideal)


def test_duplicate_evidence_is_not_counted_twice() -> None:
    sat = [{0}, {0}, {1}]
    m = evidence_metrics(sat, 2, (5,))
    assert m["recall@5"] == 1.0
    ideal = 1 + 1 / math.log2(3)
    assert m["ndcg@5"] == pytest.approx((1 + 1 / math.log2(4)) / ideal)


def test_catalogue_fills_model_facts_and_rejects_unknown_models() -> None:
    cat = embedder_catalogue()
    assert {"BAAI/bge-small-en-v1.5", "Xenova/bge-m3-int8"} <= set(cat)
    for e in cat.values():
        assert len(e["revision"]) == 40 and e["license"] and e["max_tokens"] > 0
    s = load_settings(overrides={"embedding": {"model": "nomic-ai/nomic-embed-text-v1.5-Q"}})
    assert (s.embedding.dim, s.embedding.max_tokens) == (768, 8192)
    assert s.embedding.query_prefix == "search_query: "
    with pytest.raises(ConfigError, match=r"not in configs/embedders\.yaml"):
        load_settings(overrides={"embedding": {"model": "made-up/model"}})


def test_truncation_guard_refuses_long_input() -> None:
    s = load_settings()
    if not (s.embedding_cache_path / "models--qdrant--bge-small-en-v1.5-onnx-q").exists():
        pytest.skip("bge-small not fetched (tasks.py fetch-models)")
    from shank_assistant.embeddings.fastembed_embedder import FastEmbedEmbedder

    e = FastEmbedEmbedder(
        s.embedding.model,
        s.embedding.dim,
        s.embedding_cache_path,
        max_tokens=s.embedding.max_tokens,
    )
    assert e.token_lengths(["short text"])[0] < 10
    with pytest.raises(ValidationFailed, match="refusing to truncate"):
        e.embed_documents(["word " * 600])


def _parsed() -> ParsedDocument:
    return ParsedDocument(
        "pdf", "pdf-1", [Block("paragraph", "Hello", ("S",), {"page": 1})], 1, [], True, 0.9
    )


def test_parse_cache_round_trip_and_key_isolation(tmp_path: Path) -> None:
    c = ParseCache(tmp_path, "tesseract-5.5.0|200|ocr-2.1")
    assert c.get("abc", "pdf-1") is None
    c.put("abc", "pdf-1", _parsed())
    got = c.get("abc", "pdf-1")
    assert got is not None and got.blocks[0].text == "Hello" and got.ocr_mean_confidence == 0.9
    assert c.get("abc", "pdf-2") is None  # parser bump
    assert c.get("abd", "pdf-1") is None  # different file bytes
    assert ParseCache(tmp_path, "tesseract-5.5.0|300|ocr-2.1").get("abc", "pdf-1") is None  # OCR


def test_tesseract_tsv_is_decoded_as_utf8(monkeypatch: Any) -> None:
    """exp_016: Tesseract's UTF-8 TSV was decoded with the Windows code page ("°" -> "Â°"),
    so quotes from those scan lines could never verify. The call must request UTF-8."""
    import subprocess

    from PIL import Image

    from shank_assistant.ingestion.parsers import ocr

    tsv = "level\tpage\tblock\tpar\tline\tword\tleft\ttop\twidth\theight\tconf\ttext\n"
    tsv += "5\t1\t1\t1\t1\t1\t10\t10\t40\t12\t91.0\tL1°\n"
    seen: dict[str, Any] = {}

    def fake_run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        seen.update(kw)
        out = tsv.encode("utf-8").decode(kw.get("encoding") or "cp1252", errors="replace")
        return subprocess.CompletedProcess(cmd, 0, out, "")

    monkeypatch.setattr(ocr.shutil, "which", lambda _n: "tesseract")
    monkeypatch.setattr(ocr.subprocess, "run", fake_run)
    words = ocr._tesseract_words(Image.new("RGB", (60, 30), "white"))
    assert seen.get("encoding") == "utf-8"
    assert [b[4] for _, b in words] == ["L1°"]
    assert ocr.OCR_LOGIC_VERSION == "ocr-2.2"  # parse cache keyed on it: old output not reused
