# PROJECT STATE (read first each session; keep ≤ 60 lines)
**Current phase:** 2 — complete pending approval (gate reached 2026-12-04)
**Last approved gate:** Phase 1 · **Last commit:** see `git log -1` (Phase 2 local commit; never pushed)
**Next approval needed:** `APPROVED, begin Phase 3`

## Active configuration (production)
- Profile `offline`; hosted gate closed; Gemini/Groq/OpenRouter `pending_phase6` (none excluded).
- Answer model `qwen2.5:3b-instruct` (Qwen Research Licence; P7 bakeoff decides), prompt `answer_v1`,
  num_ctx 4096, `est_ram_gb` 3.6 (Phase 2 peak 3.25–3.61 GB).
- Retrieval (ADR 0013, measured): chunker `recursive-1.1:300/380/30`, table-aware; embedder
  `BAAI/bge-small-en-v1.5` (catalogue `configs/embedders.yaml`, pinned revs, no-truncation guard);
  contextual prefix on (embedding input only). Active index `chunks_ece059c6acb0` (373 chunks).
- OCR Tesseract 5.5.0 CLI (ADR 0010); parse cache `var/cache/parsed/`; `OCR_LOGIC_VERSION` ocr-2.1.
- Corpus: 40 published docs (P1 20 + P2 20; 6 real public-domain external references,
  `data/external_sources.yaml`). Dev set v2: 76 cases (`seed_questions_p1.yaml` v2 + `dev_p2.yaml`).
- Fiscal-year questions = date range (ADR 0012). Models in `var/models/` via `tasks.py fetch-models`.
- Ollama: start manually (RUNBOOK); not left running. Never run `ollama list` first.

## Completed — `docs/FEATURES.md` F0.x, F1.x, F2.1–F2.8; ADRs 0001–0013
P2: 40-doc corpus + provenance · Tesseract OCR · 4 table-aware chunkers · embedder catalogue +
truncation guard · isolated experiment workspaces, staged runner, generated leaderboard, paired
bootstrap · FY ranges · re-checked parent expansion (not wired) · `cleanup` task · exp_002–exp_008.

## Key measured numbers (dev set, evidence-level — optimistic)
- Retrieval (exp_002, 76 cases): R@1 0.664, R@5 0.991, MRR 0.816, nDCG@10 0.856, 0 leaks,
  p50/p95 19/23 ms warm, query RAM 0.29 GB.
- End-to-end (exp_008, 30-case sample): 17/23 correct, 7/7 refusals, 0 leaks, quote verif. 27/35,
  answer p50 30 s / p95 71 s.
- No candidate significantly better (paired bootstrap); table-awareness the only significant effect.
- Tests 159 passed; coverage 80%; ruff + mypy --strict clean; pip-audit clean; validate-data 5/5.

## Commands
`python scripts/tasks.py setup|check|test|lint|typecheck|resources|seed|validate-data|probe-storage|migrate|audit|bench-llm|fetch-models|corpus|ingest|ask|run-local|eval|experiment|cleanup`
Staged experiment: `tasks.py experiment configs/experiments/exp_00N_*.yaml [--sample N] [--report-only]`;
paired compare: `scripts/compare_runs.py BASE.jsonl CAND.jsonl`.

## Open risks / deferred (details: BACKLOG.md)
1. Gains < noise on 58 ranked cases → re-test fixed_256 / bge-base / nomic on P3 corpus + larger dev set.
2. Recall@1 0.66: hybrid BM25 + reranking is the next lever (P3), not a bigger embedder.
3. Off-target but verified answer (P1-044, challenger) → answer-relevance / NLI checks (P3/P5).
4. Embedded Qdrant exclusive lock: API process must own the store (`keep_open`) → ingestion via API (P4/P6).
5. Answers ~30 s on CPU; 3B model unstable run to run; 8B deferred (RAM) → P7.
6. Tesseract is a system binary outside uv.lock; test suite takes ~56 min with coverage (OCR/ingest fixtures).
7. Dev set assistant-labelled, small categories (acl/ocr/external); held-out set in P5.
8. 360 Total Security blocks assistant PowerShell → use Bash/Python.

## Next phase (3) — read only
`docs/phase_plans/03.md` + its spec refs, this file, `docs/EXPERIMENTS.md`, `docs/experiments/exp_002.md`,
`docs/adr/0013-*.md`, `src/shank_assistant/{retrieval,evaluation}/`, `configs/base.yaml`.
