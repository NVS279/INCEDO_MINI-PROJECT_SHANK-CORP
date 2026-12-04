# PROJECT STATE (read first each session; keep ≤ 60 lines)
**Current phase:** 1 — complete pending approval (gate reached 2026-12-04)
**Last approved gate:** Phase 0 · **Last commit:** see `git log -1` (Phase 1 local commit; never pushed)
**Next approval needed:** `APPROVED, begin Phase 2`

## Active configuration
- Profile `offline` (default); hosted gate closed; Gemini/Groq/OpenRouter `pending_phase6` (none excluded;
  OpenRouter free: 20 RPM, 50 req/day without purchase — re-verify zero-credit access in P6).
- Answer model `qwen2.5:3b-instruct` (Qwen Research Licence, kept by user decision; final choice = P7
  bakeoff), prompt `answer_v1`, num_ctx 4096, `est_ram_gb` 3.6 (measured peak 3.58 GB).
- Embedder `BAAI/bge-small-en-v1.5` (fastembed 0.9.1, 384-d, MIT); OCR RapidOCR + English PP-OCRv3
  recogniser (pinned rev). Models in `var/models/` via `tasks.py fetch-models` only.
- Chunker `recursive-1.1:300/380/30`; PDF parser `pdf-1.2`. Active index `chunks_6d1e7ae24475` (137 chunks).
- Corpus: 20 P1 items (`data/metadata.csv`), facts `2026.12.1`, seed 20260401. DB: Alembic `0002`.
- Ollama: start manually (single-model settings in RUNBOOK); not left running. Never run `ollama list`
  first (it starts the desktop app with default settings).

## Completed — `docs/FEATURES.md` F0.1–F0.11, F1.1–F1.11
P0 foundation · P1: corpus generator · safe ingestion + OCR + quarantine + approvals + audit chain ·
chunker · embeddings + revisioned Qdrant · authorised dense retrieval + as-of version selection (S09
fixed in code) · grounded local answers + deterministic verification + server citations · exp_001 ·
CLI tasks. ADRs 0001–0009.

## Key measured numbers (exp_001 run 4, dev set — optimistic)
- Recall@5 0.984, MRR 0.896, hit@1 0.839; correctness 26/31; refusals 12/12; leaks 0; quote verification 39/42.
- Latency p50 30.7 s / p95 65.7 s per answer (CPU); retrieval p50 ~0.1–0.5 s.
- Tests 128 passed; coverage 85%; ruff + mypy --strict clean; pip-audit clean (Pillow 13.0.0).

## Commands
`python scripts/tasks.py setup|check|test|lint|typecheck|resources|seed|validate-data|probe-storage|migrate|audit|bench-llm|fetch-models|corpus|ingest|ask|run-local|eval|experiment`
(`run` = API/UI, Phase 4).

## Open risks / deferred
1. 8B benchmark still deferred (RAM) → Phase 7 bakeoff incl. a permissively licensed small model.
2. Answers ~30 s; 3B model not run-to-run stable; dataset rows misquoted → P3 reranker / P7 prompt + model.
3. No NLI (answers labelled provisional); no AV scan or parser sandbox/timeout.
4. 4 external items are synthetic stand-ins (SF-EXT-P1) — user decision pending on fetching real ones.
5. Dev set assistant-labelled; held-out set in P5. Coverage 85% (runner/golden untested by unit tests).
6. `py_rust_stemmers` licence UNKNOWN in metadata; old Qdrant collections accumulate.
7. 360 Total Security blocks assistant PowerShell → use Bash/Python.

## Next phase (2) — read only
`docs/phase_plans/02.md` + its spec refs, this file, `docs/experiments/exp_001.md`, `src/shank_assistant/{ingestion,chunking,embeddings,indexing}/`,
`configs/base.yaml`, `configs/experiments/exp_001.yaml`, `data/eval/seed_questions_p1.yaml`.
