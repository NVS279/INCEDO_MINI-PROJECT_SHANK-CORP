# PROJECT STATE (read first each session; keep ≤ 60 lines)
**Current phase:** 5 — HARDENED, GATE REACHED again 2026-12-17, awaiting approval (`docs/phases/phase-05-report.md` § Hardening; ADR 0021). Rollback: tag `p5-pre-hardening`.
**Last approved gate:** Phase 4 (APPROVED WITH MINOR DEFERRALS, 2026-12-16; owners in BACKLOG) · **Last commit:** `git log -1` (local only; never pushed)
**Execution rules:** V4.1 amendment `docs/V4_1_AMENDMENT.md` (ADR 0018): ~20 h budget, selective experimentation, 10B/10C deferred.
**Budget used:** P5 ≈ 2.4 h + hardening ≈ 1.9 h (12:29–14:20 IST, budget 2.5 h) = 4.3 h vs 3 h target (+1.3 h, user-requested hardening). Total ≈ 5.1 h of 20 h → ≈ 14.9 h left.
**Phase 5 corrective pass DONE (≈0.85 h, 15:14-16:05 IST):** self-assessed APPROVED WITH DEFERRALS
(phase-05-report.md); check 435 passed, cov 83 %. Standing rule for every remaining phase: report
component-, integration- AND live-application-level verification separately.
**Next decision:** CONDITIONAL AUTONOMOUS RUN (user away ~15:40-20:00 IST, 2026-12-17): finish the P5
corrective pass (routing boundary + mixed orchestration; `sql/routing.py`, `evaluation/app_eval.py`,
`tests/integration/test_routing_orchestration.py`, frozen `data/eval/routing_variations_p5.yaml`), self-assess
the P5 gate, and only if APPROVED / APPROVED WITH DEFERRALS begin Phase 6 (user-authorised conditional
advancement, not external review). Stop at the Phase 6 gate; never Phase 7 without approval. No pushes,
no paid resources, never click/override 360 Total Security prompts (skip the step, report it).

## Active configuration (production, `configs/base.yaml`)
- Profile `offline`; hosted gate closed; Gemini/Groq/OpenRouter `pending_phase6` (none excluded).
- Answer model `qwen2.5:3b-instruct` (research licence; P7 bakeoff), prompt `answer_v2`, num_ctx 4096,
  `est_ram_gb` 3.6, `min_answer_relevance` 0.2 (ADR 0017).
- Chunker `recursive-1.1:300/380/30` table-aware; embedder `BAAI/bge-small-en-v1.5`, contextual prefix.
- Retrieval: **weighted 0.5 BM25 (FTS5, ACL in SQL) + dense** (ADR 0014); reranker
  **bge-reranker-v2-m3 INT8, pool 5, 256 tokens** (ADR 0015); adaptive **off** (ADR 0016); per-document
  pool cap **off** (ADR 0020); intent pool + decomposition **off** (ADR 0021); context optimise + `list_parts` on. Active index `chunks_8b119cdc8c7f` (2,009 chunks; P5 experiments ran on `chunks_b229c76d6921`, identical except the DOC-053 date line).
- SQL route on (`sql:`): template NL→SQL over `var/business.sqlite` (`tasks.py business-db`), ADR 0020.
- OCR Tesseract 5.5.0, `OCR_LOGIC_VERSION` ocr-2.2 (UTF-8 decoding fix). Workspaces keyed on parser version.
- Corpus 180 items (178 published + DOC-097/117 quarantined). Eval: FROZEN `data/eval/golden_p5.yaml` (200: dev 120 / test 60 / confirm 20) + the 145 exposed cases as regression suite.
- Ollama: start manually (RUNBOOK); stopped after runs. Never run `ollama list` first.

## Completed — FEATURES F0.x–F5.6; ADRs 0001–0021; experiments exp_002–exp_030
P4: FastAPI (`tasks.py run`, loopback, dev personas ≠ auth), SSE stage progress + verified answer once, owner-scoped
re-authorized history (migration 0003), citation viewer (exact/approximate page boxes, text spans), React UI,
vitest 7 + live Playwright (system Edge) 4. API owns embedded Qdrant: don't `ingest` while it runs.
P3: hybrid BM25 + dense · cross-encoder reranking · rules router (11 intents), rewrite, glossary,
quarters, multi-part split · bounded adaptive retrieval (not selected) · context assembly, authority
labels, conflict notes · verification refinements + source-side relevance · serving benchmark ·
answer-level reports · per-case checkpoint/resume (`--resume`, `--ids`) · OCR UTF-8 fix.

## Key measured numbers (P5, evidence-level; ADR 0020)
- Regression (145 historical labels): R@1/R@5/MRR 0.750/0.958/0.893 (P3, 63 items) → 0.625/0.917/0.809 (180 items).
- P5 dev 120: 0.601/0.880/0.798; held-out test+confirm: 0.763/0.956/0.905, 0 leaks. Multi-hop all-hops dev 7/16, held-out 11/12.
- Serving p95 2.20 s (> 2 s, P9). SQL (structured scoring, hardened parser) dev 21/21, held-out 14/14, 0 leaks.
- Hardening (ADR 0021): post-hoc adjudicated 145: 0.758/0.958/0.902, multi-hop 5/11 (7/11 with decomposition, off: p95 5.4 s).
  Eval views: errata `golden_p5_v1_2.yaml`, `regression_145_adjudicated.yaml` (post-hoc), `sql_expectations_p5.yaml`.

## Key measured numbers (P3, dev, evidence-level)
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
2. P3-052: authorized near-miss distractor answered instead of refused → claim–question entity check (moved P5 → P7: not in the P5 instruction scope; D3-3).
3. Claims that echo sub-questions pass verification (P3-025) → claim-form check (moved P5 → P7; D3-6).
4. Serving p95 2.25 s on the 180-item index (> 2 s); MiniLM pool 10 0.81 s but significant MRR loss (P9, D3-4).
5. API owns the embedded Qdrant store; ingestion through the API in P6. Cancel can't abort an in-flight LLM call (P9).
6. Eval sets assistant-validated (not human-approved); 40-case calibration pack awaits user review in P7. 3B noise ±4 cases run to run.
7. `tasks.py check` ≈ 2.5 min (377 tests, coverage 84 %).
8. 360 Total Security blocks assistant PowerShell → use Bash/Python.

## Next phase (6) — only after `APPROVED, begin Phase 6`
`docs/phase_plans/06.md` + its spec refs, this file, BACKLOG (P4 deferrals owned by P6, Phase 5 findings).
