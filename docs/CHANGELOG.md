# Changelog
## 0.2.0 — Phase 2 parsing, chunking and embedding experiments (2026-12-04)
- Corpus 20 → 40 documents (cumulative build); 4 synthetic external stand-ins replaced by 6 U.S. federal public-domain pages with URL/licence/sha256 provenance; dev set v2 (76 cases, changelog in the YAML).
- OCR: Tesseract 5.5 default (measured WER 1.7–5.9 % vs RapidOCR 7–24 %); parse cache keyed by file hash + parser + OCR engine/version/DPI/logic.
- Chunkers: fixed+overlap, heading-aware parent-child, semantic (plus recursive), all table-aware with exact slices; parent expansion with ACL/version re-checks (not wired).
- Embedder catalogue with pinned revisions (bge-small/base, nomic v1.5, bge-m3 INT8), model prefixes, contextual prefix on embedding input only, no-truncation guard.
- Experiments: isolated per-variant workspaces, staged runner (one process per variant), evidence-level metrics, paired bootstrap, generated leaderboard and reports (exp_002–exp_008). Selected: keep recursive 300 + bge-small + prefix (ADR 0013).
- Fiscal-year questions as date ranges (ADR 0012). `cleanup` task for old collections and workspaces.
- Fixed during the phase: per-query embedded-store reopen (p50 150–950 ms → 19 ms), RAM sampler stalling queries (p95 spikes), stale parse cache after OCR change, Tesseract word order on rotated scans, punctuation dragging OCR confidence, `deep_merge` merging chunker params across plugins.
## 0.1.0 — Phase 1 offline walking skeleton (2026-12-04)
- Deterministic 20-item multi-format corpus generator (PDF, scanned PDF, DOCX, PPTX, XLSX, CSV, HTML, MD) + manifest.
- Ingestion: pre-parse safety checks, native parsers, RapidOCR (English recogniser), offset-preserving normalisation, quarantine, dedup by hash + parser/chunker version, authorised submit/approve/publish with hash-chained audit.
- Recursive structure-aware chunker; BGE-small (fastembed ONNX) embeddings with SQLite cache; revisioned embedded Qdrant with atomic activation.
- Authorised dense retrieval (filter before scoring, catalog re-auth) + deterministic as-of version selection (S09 regression test).
- Grounded local answers (Ollama qwen2.5:3b, JSON schema) with deterministic quote/number verification, server-built citations, generic refusals, `unavailable` status.
- Evaluation: 44-case dev seed set, exp_001 retrieval + full runs; CLI tasks `fetch-models`, `corpus`, `ingest`, `ask`, `eval`, `experiment`.
- Security: pip-audit found 76 advisories in Pillow 11.3.0 (used on the untrusted OCR image path); upgraded Pillow 13.0.0 + fastembed 0.9.1 (0.7.x capped Pillow < 12). pip-audit clean afterwards. Scanned-PDF bytes changed with the new Pillow, so the corpus was regenerated, re-ingested and all evaluations re-run on the final state.
- Fixed during the phase: admission lock double-counted a warm model; verifier missed OCR-glued numbers, rejected whitespace/ellipsis variants and drifted citation spans; encrypted PDFs were labelled corrupt (pdfplumber wraps pdfminer errors); long paragraphs split without overlap; OCR default recogniser dropped word spaces.
## 0.0.1 — Phase 0 (2026-12-04)
- Project skeleton, uv lock, task runner, CI workflow definition.
- Config, errors, request IDs, classification, egress policy + guarded transport, LLM gateway contract,
  heavy-model lock, SQLite/Alembic/FTS5 + Qdrant probes.
- Company facts, authority model, policy registry, 500-employee generator, 180-item corpus plan, validators.
- Local LLM smoke: qwen2.5:3b-instruct pulled (Qwen Research License) and benchmarked twice (9/10); llama3 8B refused by admission lock (RAM).
- Fixed: benchmark RAM sampler missed Ollama's `llama-server.exe` child process.
- Fixed: "unclosed database" ResourceWarnings from qdrant-client local mode (safe opener; no local delete_collection) and a socket leak in a test; pytest now treats ResourceWarning as an error.
- OpenRouter status changed from blocked to pending re-verification (not permanently excluded).
- pytest upgraded 8.4.2 → 9.2.0 to fix advisory PYSEC-2026-1845 found by pip-audit.
