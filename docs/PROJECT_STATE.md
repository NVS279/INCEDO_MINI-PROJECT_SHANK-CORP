# PROJECT STATE (read first each session; keep ≤ 60 lines)
**Current phase:** 5 — IN PROGRESS (started 2026-12-16 22:45 IST; clarifications in `docs/phase_plans/05.md`)
**Last approved gate:** Phase 4 (APPROVED WITH MINOR DEFERRALS, 2026-12-16; owners in BACKLOG) · **Last commit:** `git log -1` (local only; never pushed)
**Execution rules:** V4.1 amendment `docs/V4_1_AMENDMENT.md` (ADR 0018): ~20 h budget, selective experimentation, 10B/10C deferred.
**Budget used:** V4.1 docs + P4 ≈ 0.8 h of 20 h (P4 budget 2 h) → ≈ 19.2 h left; contingency ≈ 2.7 h.
**Next decision:** user approves Phase 5 (`docs/phases/phase-04-report.md`).

## Active configuration (production, `configs/base.yaml`)
- Profile `offline`; hosted gate closed; Gemini/Groq/OpenRouter `pending_phase6` (none excluded).
- Answer model `qwen2.5:3b-instruct` (research licence; P7 bakeoff), prompt `answer_v2`, num_ctx 4096,
  `est_ram_gb` 3.6, `min_answer_relevance` 0.2 (ADR 0017).
- Chunker `recursive-1.1:300/380/30` table-aware; embedder `BAAI/bge-small-en-v1.5`, contextual prefix.
- Retrieval: **weighted 0.5 BM25 (FTS5, ACL in SQL) + dense** (ADR 0014); reranker
  **bge-reranker-v2-m3 INT8, pool 5, 256 tokens** (ADR 0015); adaptive **off** (ADR 0016);
  context optimise + `list_parts` on. Active index `chunks_5448ea9418ed` (581 chunks, 581 BM25 rows).
- OCR Tesseract 5.5.0, `OCR_LOGIC_VERSION` ocr-2.2 (UTF-8 decoding fix). Workspaces keyed on parser version.
- Corpus 63 items (62 published + 1 quarantined). Dev set 145 cases (4 files in `data/eval/`).
- Ollama: start manually (RUNBOOK); stopped after runs. Never run `ollama list` first.

## Completed — FEATURES F0.x–F4.5; ADRs 0001–0019; experiments exp_002–exp_019
P4: FastAPI (`tasks.py run`, loopback, dev personas ≠ auth), SSE stage progress + verified answer once, owner-scoped
re-authorized history (migration 0003), citation viewer (exact/approximate page boxes, text spans), React UI,
vitest 7 + live Playwright (system Edge) 4. API owns embedded Qdrant: don't `ingest` while it runs.
P3: hybrid BM25 + dense · cross-encoder reranking · rules router (11 intents), rewrite, glossary,
quarters, multi-part split · bounded adaptive retrieval (not selected) · context assembly, authority
labels, conflict notes · verification refinements + source-side relevance · serving benchmark ·
answer-level reports · per-case checkpoint/resume (`--resume`, `--ids`) · OCR UTF-8 fix.

## Key measured numbers (dev, evidence-level)
- Retrieval (exp_017 fixed): R@1 0.750, R@5 0.958, MRR 0.893, 0 leaks; p95 1.78 s idle benchmark,
  2.0–2.8 s in-run with LLM resident.
- Final answers (exp_019): 93/120 (77.5 %), +0.108 significant vs Phase 2 config; multi-hop 6/12,
  multi-part 12/23, refusals 21/24, 0 unauthorized access; answer p50/p95 37/67 s.
- Adaptive: multi-hop all-hops 8/12 → 11/12 but answers −0.261 (sig.) and p95 ~5 s → rejected.

## Commands
`python scripts/tasks.py setup|run|ui-build|ui-test|check|test|test-fast|test-security|test-integration|lint|typecheck|ingest|ask|eval|experiment|answer-report|bench-serving|cleanup|fetch-models`
Experiment: `scripts/run_experiment.py CONFIG --mode retrieval|full [--variant V] [--resume] [--ids A,B]`.

## Open risks / deferred (details: BACKLOG.md)
1. Multi-hop 50 % and correctness 77.5 % < gate: 3B generator merges/paraphrases multi-source claims → P7 bakeoff / per-part generation.
2. P3-052: authorized near-miss distractor answered instead of refused → claim–question entity check (P5).
3. Claims that echo sub-questions pass verification (P3-025) → claim-form check (P5).
4. In-run retrieval p95 > 2 s beside the LLM; MiniLM pool 10 (p95 0.71 s) is the measured fallback (P9).
5. API owns the embedded Qdrant store; ingestion through the API in P6. Cancel can't abort an in-flight LLM call (P9).
6. Dev set assistant-labelled, small categories; held-out set in P5. 3B noise ±4 cases run to run.
7. Test suite ~1 h with coverage; use split targets in the inner loop.
8. 360 Total Security blocks assistant PowerShell → use Bash/Python.

## Next phase (5) — only after `APPROVED, begin Phase 5`
`docs/phase_plans/05.md` (item 5 superseded by V4.1 §5/§7) + its spec refs, this file, BACKLOG "Phase 3 deferrals".
