"""Explicit, operator-run download of the small local models (the ONLY step that downloads).

Runtime code loads models with `local_files_only=True`, so the app never fetches anything on its
own. This script fetches permissively licensed assets listed in configs/embedders.yaml (each
well under the 1 GB approval threshold) and the RapidOCR recogniser (pinned revision):
  * default: the configured embedder (BAAI/bge-small-en-v1.5, ~67 MB) + RapidOCR (~9 MB)
  * --nli: the Phase 7 claim-verification NLI model (cross-encoder/nli-deberta-v3-xsmall,
    INT8 ONNX, ~98 MB, Apache-2.0, pinned revision)
  * --embedders all | name[,name]: Phase 2 experiment candidates (bge-base 218 MB, nomic 138 MB,
    bge-m3 int8 590 MB)
After each download the resolved Hugging Face revision is compared with the catalogue pin; a
different upstream revision fails the fetch (review before use) instead of being used silently.
The Ollama answer model is pulled separately with `ollama pull` (see docs/RUNBOOK.md).

Usage: python scripts/fetch_models.py [--dry-run] [--embedders all|model[,model]]
"""

from __future__ import annotations

import argparse
from pathlib import Path

from shank_assistant.core.config import embedder_catalogue, load_settings, reranker_catalogue
from shank_assistant.embeddings.fastembed_embedder import register_custom


def resolved_revision(cache_dir: Path, hf_repo: str) -> str | None:
    ref = cache_dir / f"models--{hf_repo.replace('/', '--')}" / "refs" / "main"
    return ref.read_text(encoding="utf-8").strip() if ref.is_file() else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="print what would be fetched")
    ap.add_argument("--embedders", default="", help="'all' or comma-separated catalogue names")
    ap.add_argument(
        "--rerankers", default="", help="'all' or comma-separated configs/rerankers.yaml names"
    )
    ap.add_argument(
        "--nli", action="store_true", help="the claim-verification NLI model (~98 MB, Apache-2.0)"
    )
    ns = ap.parse_args()
    s = load_settings()
    ing = s.ingestion
    catalogue = embedder_catalogue()
    if ns.embedders == "all":
        names = list(catalogue)
    elif ns.embedders:
        names = [n.strip() for n in ns.embedders.split(",")]
    else:
        names = [s.embedding.model]
    ocr_dir = s.data_path / ing.ocr_cache_dir
    for n in names:
        e = catalogue[n]
        print(
            f"embedder : {n} <- {e['hf_repo']}@{e['revision'][:12]} "
            f"({e['disk_mb']} MB, {e['license']})"
        )
    print(
        f"ocr rec  : {ing.ocr_rec_repo}@{ing.ocr_rec_revision[:12]}/{ing.ocr_rec_file} -> {ocr_dir}"
    )
    rcat = reranker_catalogue()
    rnames = list(rcat) if ns.rerankers == "all" else [x for x in ns.rerankers.split(",") if x]
    for n in rnames:
        r = rcat[n]
        src = f"{r['hf_repo']}@{r['revision'][:12]}"
        print(f"reranker : {n} <- {src} ({r['disk_mb']} MB, {r['license']})")
    v = s.verification
    nli_files = ("config.json", "tokenizer.json", v.nli_file)
    if ns.nli:
        print(
            f"nli      : {v.nli_repo}@{v.nli_revision[:12]} {list(nli_files)} (~98 MB, Apache-2.0)"
        )
    if ns.dry_run:
        return 0
    from fastembed import TextEmbedding
    from huggingface_hub import hf_hub_download

    failed = 0
    for n in names:
        e = catalogue[n]
        register_custom(n)
        TextEmbedding(n, cache_dir=str(s.embedding_cache_path))
        got = resolved_revision(s.embedding_cache_path, e["hf_repo"])
        ok = got == e["revision"]
        failed += not ok
        print(f"{'ok' if ok else 'REVISION MISMATCH'}: {n} revision {got}")
    if rnames:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        for n in rnames:
            r = rcat[n]
            TextCrossEncoder(r["fastembed_name"], cache_dir=str(s.embedding_cache_path))
            got = resolved_revision(s.embedding_cache_path, r["hf_repo"])
            ok = got == r["revision"]
            failed += not ok
            print(f"{'ok' if ok else 'REVISION MISMATCH'}: {n} revision {got}")
    if ns.nli:  # pinned revision: a different upstream revision is never fetched silently
        for f in nli_files:
            hf_hub_download(
                v.nli_repo,
                f,
                revision=v.nli_revision,
                cache_dir=str(s.data_path / s.reranking.cache_dir),
            )
        ok = v.model_dir(s.data_path / s.reranking.cache_dir).joinpath(v.nli_file).is_file()
        failed += not ok
        print(f"{'ok' if ok else 'MISSING'}: NLI {v.nli_repo}@{v.nli_revision[:12]}")
    path = hf_hub_download(
        ing.ocr_rec_repo, ing.ocr_rec_file, revision=ing.ocr_rec_revision, cache_dir=str(ocr_dir)
    )
    print("ok:", path)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
