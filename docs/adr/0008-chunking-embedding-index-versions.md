# ADR 0008 — Baseline chunking, embedder, Qdrant revisions and deterministic version selection
Status: accepted (baseline; Phase 2/3 run one-variable experiments against it)

## Context
Phase 1 needs a working, measurable retrieval baseline that later phases improve one variable at a
time. Retrieval must never return text the user may not read, and must pick the policy version in
force on the question's date (the 3B model failed this in Phase 0 smoke test S09).

## Decisions
1. **Chunker:** recursive, structure-aware, 300 target / 380 max tokens / 30 overlap. Chunks are
   exact slices of the normalised document text (offsets are citation spans); table rows are never
   mixed with prose; a heading path is stored per chunk. *Alternatives:* fixed windows (break tables),
   semantic chunking (needs an embedding pass per split; Phase 2 experiment).
2. **Embedder:** `BAAI/bge-small-en-v1.5` via fastembed (ONNX INT8, 384-dim, ~65 MB, MIT), query
   prefix per model card, SQLite embedding cache keyed by (model, text hash). *Alternatives:*
   bge-base / e5 / nomic (heavier; Phase 2 bakeoff), Ollama embeddings (shares the LLM server and
   lock). Runtime loads with `local_files_only=True`; only `tasks.py fetch-models` downloads.
3. **Vector store:** embedded Qdrant; every build writes a new collection named by a revision hash
   of (chunks, embedder, dim) and is activated atomically through `app_meta.active_index` after a
   count check. Collections are never deleted in place (qdrant-client local-mode file leak, ADR 0002).
   The retriever refuses to search if the active index was built with a different embedder/dim.
4. **Access filter before scoring:** Qdrant payload filter on principals + lifecycle +
   classification, then every hit is re-authorised against the SQLite catalog (`can_read`); drops
   are audited. Payload text is never used for citations — catalog text is.
5. **Version selection in code, not in the prompt:** `retrieval/as_of.py` parses ISO, D-M-Y, M-D-Y,
   month-year and FY expressions and "compare/change" intent. Qdrant filters
   `eff_from ≤ as_of ≤ eff_to`; `select_versions` then keeps only the latest-effective version per
   policy. Future-effective versions are never returned for a past/current date (S09 regression test
   in `tests/unit/test_as_of_and_versions.py`). Compare mode keeps all versions up to the date.

## Evidence (exp_001 retrieval, 31 gold cases)
Recall@5 0.984, hit@1 0.839, hit@5 1.0, MRR 0.896, 0 leaks; search p50 32 ms. Small, assistant-
labelled dev set → optimistic; held-out evaluation arrives in Phase 5.

## How to change
Chunker/embedder are selected in `configs/base.yaml` (`chunking.name`, `embedding.name/model`) via
registries; changing either triggers a new index revision automatically.
