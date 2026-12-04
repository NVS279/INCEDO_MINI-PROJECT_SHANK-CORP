# Phase 2 report — Parsing, chunking and embedding experiments
**Status:** complete, awaiting approval (gate reached 2026-12-04). Phase 3 not started.

## Goal
Find the best retrieval configuration for a CPU-only 16 GB laptop with focused, measured
experiments on a harder corpus. No Phase 3+ features (no BM25, reranker, NLI, API/UI).

## Delivered vs plan (`docs/phase_plans/02.md`)
| Plan item | Delivered | Evidence |
|---|---|---|
| ~40 validated docs, harder mix | 40 published: long hierarchical policies (DOC-019/086), financial tables + datasets (DOC-043/078/102/106/173), 4 scans, superseded/current/future versions (WFH, expense, referral), similar/conflicting docs, restricted HR/legal/exec docs | F2.1; corpus asserts; `test_corpus_and_ingestion.py` |
| Legally reusable public references | 6 U.S. federal public-domain pages (CISA×2, FTC, IRS, DOL, Ready.gov) with URL, publisher, retrieval date, licence, sha256; marked "not a SHANK CORP policy" | `data/external_sources.yaml`, `test_external_sources.py`, trap T15 |
| Parser improvements only for measured problems | OCR: Tesseract replaces RapidOCR (WER 1.7–5.9 % vs 7.0–24.1 %); boxes + line ids kept; parse cache | ADR 0010, `docs/experiments/ocr_quality.json` |
| 4 chunkers, table-aware enhancement, prefix on embedding input only | fixed, recursive, parent-child, semantic; whole table rows; exact slices | F2.3, `test_chunkers.py` (12) |
| Sizes 256/512/1024, overlap ~10 % | 256/300 measured; 512 infeasible on bge-small (refused, not truncated); 512/1024 on 8192-token models | exp_004, exp_007 |
| Parent expansion with auth + version checks | `retrieval/parent.py` + 5 security tests; not wired (parent-child not selected) | F2.7 |
| Embedders bge-small/base, nomic v1.5, bge-m3 | all 4 fetched (965 MB total, each < 1 GB), revisions verified, measured | exp_005, MODEL_REGISTRY |
| Staged experiments A–H, generated leaderboard | exp_002–exp_008; LEADERBOARD + per-exp reports generated from code; paired bootstrap | `docs/EXPERIMENTS.md` |
| Phase 1 limitations | FY ranges (ADR 0012), historical regression cases, OCR, index cleanup, dev set v2 with changelog | F2.6, F2.8 |
| E2E selected vs baseline | 30-case full runs with local qwen2.5:3b | exp_008 |

## Chunker comparison (bge-small, prefix on, 76 dev cases — exp_003/004)
| Chunker | Chunks | R@1 | R@5 | MRR | p50 ms | Build s | vs baseline (MRR, 95 % CI) |
|---|---|---|---|---|---|---|---|
| recursive 300 (baseline) | 373 | 0.664 | **0.991** | 0.816 | 19 | 10.4 | — |
| fixed 300 | 213 | 0.698 | 0.940 | 0.822 | 15 | 28.9 | +0.006 [−0.062, +0.068] |
| fixed 256 | 225 | **0.733** | 0.957 | **0.848** | 19 | 8.5 | +0.032 [−0.023, +0.086] |
| parent-child 300 | 409 | 0.664 | 0.940 | 0.802 | 24 | 15.7 | −0.014 [−0.041, +0.012] |
| semantic 300 | 249 | 0.647 | 0.974 | 0.800 | 19 | 37.6 | −0.016 [−0.078, +0.044] |
| recursive 256 | 380 | 0.647 | 0.991 | 0.806 | 23 | 7.7 | n.s. |
| fixed 300 without table-awareness | 132 | 0.638 | 0.879 | 0.773 | 16 | 29.0 | R@5 −0.112 [−0.198, −0.035] **significant** |
| recursive/fixed 512 | — | — | — | — | — | — | **infeasible**: inputs up to 599 tokens > 512 limit |

## Embedding comparison (fixed 256, prefix on — exp_005; long chunks exp_007)
| Embedder | Limit | R@1 | R@5 | MRR | p50 / p95 ms | Query RAM | Build (225 chunks) |
|---|---|---|---|---|---|---|---|
| bge-small (384-d) | 512 | 0.733 | 0.957 | 0.848 | 15 / 18 | **0.29 GB** | **8.5 s**, 0.44 GB |
| bge-base (768-d) | 512 | 0.733 | 0.957 | 0.855 | 41 / 47 | 0.66 GB | 76 s, 1.02 GB |
| nomic v1.5 (768-d) | 8192 | 0.750 | 0.957 | 0.853 | 27 / 32 | 0.33 GB | 46 s, 1.78 GB |
| bge-m3 INT8 dense (1024-d) | 8192 | 0.698 | **1.000** | 0.831 | 42 / 51 | 1.22 GB | 120 s, 2.24 GB |
| nomic, fixed 512 / 1024 | 8192 | 0.716 / 0.647 | 0.940 / 0.922 | 0.825 / 0.786 | 31 / 31 | 0.33 GB | 40 / 38 s |
| bge-m3, fixed 512 | 8192 | 0.698 | 0.983 | 0.829 | 49 | 1.22 GB | 116 s |
None significantly different from bge-small. bge-m3 parity with FP32 BGE-M3 unverified (INT8 dense export only).
Prefix (exp_006): off ⇒ MRR −0.044 on both fixed_256 and recursive_300 (consistent; kept on).

## Selected configuration and justification (ADR 0013)
**recursive 300/380/30 + table-aware + bge-small + contextual prefix — i.e. the Phase 1 retrieval
settings, now with evidence.** Rule fixed before the runs: replace the baseline only if the paired
95 % CI excludes 0 and the cost fits; otherwise the cheaper configuration wins. No candidate met
it. The best-mean challenger (fixed 256) lost end to end: **17/23 vs 15/23 correct answers,
7/7 vs 6/7 correct refusals, quote verification 27/35 vs 22/31** (exp_008, 30-case sample) — its
Recall@5 losses removed evidence the model needed. Larger embedders cost 2–4× query RAM and
5–14× build time for no measurable gain.

## Before / after
| Metric | Phase 1 (exp_001) | Phase 2 (exp_002 / exp_008) |
|---|---|---|
| Corpus / dev cases | 20 docs / 44 | 40 docs / 76 (v2) |
| Recall@5 | 0.984 (document-level, optimistic) | 0.991 (evidence-level); R@1 0.664 now visible |
| Scan OCR WER | 7–24 % (RapidOCR) | 1.7–5.9 % (Tesseract), 4–8× faster |
| FY mid-year policy change | wrong (old version only) | both versions with dates (P2-013) |
| Warm retrieval p50 / p95 | ~100–500 ms | 19 / 23 ms (persistent store client, sampler fix) |
| End-to-end correct / refusals | 26/31, 12/12 (44 cases) | 17/23, 7/7 (30-case sample) — different sets, not comparable |

## RAM and latency
Retrieval-only process 0.29 GB peak (bge-small). Ollama tree peak 3.25–3.61 GB; system minimum
available 3.64–3.93 GB during full runs (started at 7.05–7.33 GB). Answer p50 30 s, p95 71 s (CPU,
dominated by prompt evaluation). Heavy models run one process at a time; Ollama stopped for
retrieval-only runs and after the end-to-end run.

## Tests and checks
`tasks.py check`: ruff clean, mypy --strict clean (82 files), **159 tests passed** (P1: 128),
coverage 80 % (P1 85 %; new experiment CLIs are thin and tested through integration). New tests:
chunkers (12), parent expansion security (5), workspace isolation + drift (2), Phase 2 components
(metrics, catalogue, truncation guard, parse cache), cleanup, paired bootstrap, external provenance,
FY range. `validate-data` 5/5 PASS; `pip-audit` no known vulnerabilities; dev set v2 VALID (76).

## Security findings
- 0 leaks and 0 re-authorization drops in all 21 completed retrieval rows and both end-to-end runs.
- Workspaces copy ACLs verbatim and run the unchanged secure retriever; drifted files are refused.
- Parent expansion cannot widen access: revoked ACL, withdrawn, out-of-version, missing doc ⇒ child kept.
- Truncation guard prevents an index whose cited text was never searchable.
- Finding: an off-target but quote-verified answer to an unanswerable question (P1-044,
  challenger config) — deterministic verification checks quotes, not relevance → P3/P5.
- External references are attributed and labelled; no internal content left the machine (HTTPS GET only).

## Limitations
Dev set small and assistant-labelled (58 ranked cases; acl/ocr/external categories tiny); tuning
only on dev, no test set touched. Latency varies 15–34 ms p50 between identical runs. Tesseract is
outside uv.lock. bge-m3 parity unverified. Parent expansion not wired. Test suite ~56 min with
coverage. MiniLM / multilingual-E5 not fetched (no identified need).

## Interview learning
1. A lenient metric hides problems: evidence-level scoring turned "98 %" into "answer first only 66 % of the time".
2. Decide the selection rule before the experiment; with small sets most gains are noise.
3. Retrieval metrics are a proxy: the best-ranking challenger produced fewer correct answers.
4. Hard limits must fail loudly: silent truncation would make cited text unsearchable.
5. Profile the harness first — two measurement bugs dwarfed every model difference in latency.
6. On constrained hardware, cost (RAM, build time) decides between equals.

**STOP — awaiting `APPROVED, begin Phase 3`.**
