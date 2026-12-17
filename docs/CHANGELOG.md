# Changelog
## 0.6.0 — Phase 6 real sign-in, department governance, free hosted providers behind the egress gate (2026-12-17)
- Argon2id + hashed server-side sessions, lockout, admin/auditor separation; dev personas off by default.
- Upload → review → publish with advisory classifier, sensitivity quarantine, joint approval, retire/revoke, versions.
- Groq/Gemini/OpenRouter adapters (opt-in `hosted` profile) with allowlists, quotas, circuit breaker, payload scan, local fallback.

## 0.5.2 — Phase 5 corrective pass: clause routing, mixed orchestration, app-level eval (2026-12-17)
- Clause-level document/SQL/mixed routing; mixed answers keep both components or name the missing one.
- SQL guards: unapplied entity/period, value-vs-listing, currency as unit -> `unsupported`.
- Application-level evaluation (`scripts/eval_app.py`); previous SQL scores relabelled parser-level.

## 0.5.1 — Phase 5 hardening: correct scoring, label errata, stage diagnosis, ingestion fix (2026-12-17)
- Structured SQL scoring (operation + value + unit + leak; reference SQL audited against the DB); count-vs-amount and "headcount" parser fixes built on dev fixtures (ADR 0021).
- Strict document-answer matching (value tokens, word boundaries, units nearby); errata v1.2 (G5-D003 answerable + units) as a generated view; frozen set untouched.
- Unanswerable audit by full-text search of all documents and tables; post-hoc adjudication of all 26 rank-loss cases under a fixed rule (separate view, labelled post-hoc).
- Per-stage retrieval tracing + loss classification (`scripts/diagnose_retrieval.py`); experiments A (pool 10) and E (intent pool, bounded decomposition) measured; none selected as default.
- Fixes: "chat history" no longer switches on version-compare (superseded DOC-152 in G5-C011); metadata-only changes (ACL, supersedes, …) now re-process and re-approve instead of being skipped (stale DOC-168 link).
## 0.5.0 — Phase 5 secure NL→SQL, table citations, 180-item corpus, frozen evaluation (2026-12-17)
- Secure NL→SQL route (template parser, AST allowlist, authorized TEMP tables, read-only sandbox), row/field data scopes, `[Dn]` SQL citations re-executed under current access (ADR 0020).
- Reusable table-citation view for spreadsheet cells and SQL results; XLSX/PPTX citation correctness + authorization tests.
- Corpus 63 → 180 items (8 more public-domain references), canonical business tables aligned with documents, near-duplicate check.
- Frozen 200-case set (dev 120 / test 60 / confirm 20) with evidence families, revalidation + errata records, judge-calibration pack.
- Retrieval regression on 180 items (R@5 0.958 → 0.917 historical; held-out 0.956); challengers cap/adaptive/MiniLM rejected; serving p95 2.25 s.
- Fix: duplicate POL-OPS-CSLA registry entry and DOC-053 effective date. Tests 250 → 328 (coverage 85 %).
## 0.4.0 — Phase 4 local API, React UI and citation viewer (2026-12-16)
- V4.1 execution amendment recorded (`docs/V4_1_AMENDMENT.md`, ADR 0018); Phase 3 approved with deferrals D3-1…D3-7.
- FastAPI app: dev personas (local only), owner-scoped conversations, SSE ask (stage progress + verified answer only), cancel, CSRF guard, security headers (ADR 0019, `docs/API.md`).
- Citation viewer: server-side span → PDF page image with exact/approximate boxes or exact text span; reauthorized page images.
- React/Vite/TS/Tailwind UI with accessible states; vitest (7) + live Playwright on system Edge (4).
- Tests 231 → 250 (coverage 84 %); answer service gains a stage-only `progress` hook.
## 0.3.0 — Phase 3 hybrid retrieval, reranking and query understanding (2026-12-16, gate criteria not all met)
- Corpus 40 → 63 items (62 published + 1 quarantined unknown scan) with look-alikes, identifiers, conflicts, multi-hop and unanswerables; dev set 145 cases (P3 + 14 multi-part cases written before any run).
- Hybrid retrieval: SQLite FTS5 BM25 per index revision with ACL + effective dates inside SQL, weighted 0.5 fusion with dense (ADR 0014); fails closed on index inconsistency.
- Cross-encoder reranking: none / MiniLM / bge-base / bge-v2-m3 measured; selected v2-m3 INT8, pool 5, 256 tokens, unloaded under RAM pressure before LLM admission (ADR 0015).
- Rules router (11 intents), follow-up rewrite, glossary expansion, fiscal quarters, multi-part split; bounded adaptive retrieval implemented, not selected (ADR 0016).
- Context assembly (dedupe, table-row trim, budget, authority labels, conflict notes, sub-question list); prompt answer_v2; source-side answer relevance (threshold 0.2) and verification refinements (ADR 0017).
- Evaluation: answer-level reports, balanced serving benchmark, per-case checkpoint/resume and targeted `--ids` re-runs; exp_009–exp_019. Final: 93/120 correct (+0.108 significant vs Phase 2 config), multi-hop 6/12, 0 unauthorized access.
- Fixed during the phase: OCR output decoded with the Windows code page (mojibake; ocr-2.2), workspaces ignoring parser changes, crash on empty assembled context, provider RAM probe outside error handling, P1-037 label.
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
