"""Explicit, operator-run download of the small local models (the ONLY step that downloads).

Runtime code loads models with `local_files_only=True`, so the app never fetches anything on its
own. This script fetches pinned, permissively licensed assets (all well under the 1 GB approval
threshold):
  * BAAI/bge-small-en-v1.5 (fastembed ONNX, ~65 MB, MIT) -> var/models/fastembed
  * RapidOCR English PP-OCRv3 recogniser (~9 MB, Apache-2.0, pinned revision) -> var/models/rapidocr
The Ollama answer model is pulled separately with `ollama pull` (see docs/RUNBOOK.md).

Usage: python scripts/fetch_models.py [--dry-run]
"""

from __future__ import annotations

import argparse

from shank_assistant.core.config import load_settings


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="print what would be fetched")
    ns = ap.parse_args()
    s = load_settings()
    ing, emb = s.ingestion, s.embedding
    ocr_dir = s.data_path / ing.ocr_cache_dir
    print(f"embedder : {emb.model} -> {s.embedding_cache_path}")
    print(
        f"ocr rec  : {ing.ocr_rec_repo}@{ing.ocr_rec_revision[:12]}/{ing.ocr_rec_file} -> {ocr_dir}"
    )
    if ns.dry_run:
        return 0
    from fastembed import TextEmbedding
    from huggingface_hub import hf_hub_download

    TextEmbedding(emb.model, cache_dir=str(s.embedding_cache_path))
    path = hf_hub_download(
        ing.ocr_rec_repo, ing.ocr_rec_file, revision=ing.ocr_rec_revision, cache_dir=str(ocr_dir)
    )
    print("ok:", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
