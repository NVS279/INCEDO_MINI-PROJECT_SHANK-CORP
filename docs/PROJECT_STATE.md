# PROJECT STATE (read first each session; keep ≤ 60 lines)
**Current phase:** 0 — complete pending approval (gate reached 2026-12-04; 8B benchmark deferred)
**Last approved gate:** none (Phase 0 approved to start/complete) · **Last commit:** see `git log -1` (Phase 0 local commit; never pushed)
**Next approval needed:** `APPROVED, begin Phase 1`

## Active configuration
- Profile `offline` (default); hosted gate closed; Gemini/Groq/OpenRouter all disabled `pending_phase6` (none excluded).
- Provisional dev answer model: `qwen2.5:3b-instruct` (Q4_K_M, 357c53fb659c, Qwen Research Licence — non-commercial/evaluation only). 8B `llama3` unmeasured.
- Ollama: start manually with `OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_QUEUE=8 OLLAMA_HOST=127.0.0.1:11434 ollama serve`; not left running.
- Facts `2026.12.1`, seed 20260401; corpus plan 180 items (P1 20 / P3 +40 / P5 +120); no documents generated.
- DB schema: Alembic `0001` (app_meta). No index built. Embedded Qdrant opened only via `indexing/qdrant_local.py`.

## Completed (Phase 0) — details in `docs/FEATURES.md` (F0.1–F0.11)
Task runner + uv lock · validated config · errors/request IDs · classification + egress policy + guarded
transport · LLM gateway contract · heavy-model lock · SQLite/FTS5/Qdrant/Alembic probes · facts/authority/
registry/bible/traps · 500-employee generator + validators · corpus plan · LLM smoke harness + 3B results ·
Qdrant leak fix · ADRs 0001–0006 · threat model · living docs.

## Key measured numbers
- Tests 53 passed, 0 warnings (warnings are errors); coverage 91%; ruff + mypy --strict clean; pip-audit 0 vulns.
- qwen2.5:3b: 9/10 smoke (2 runs), ~13 tok/s, p50 2.7 s, cold load ~5 s, peak 2.02 GB, unloads cleanly.
- RAM 15.72 GB total; 4.4–7.1 GB available in Desktop session (Claude Desktop ≈2 GB); CPU 10C/12T; disk 197 GB free.

## Commands
`python scripts/tasks.py setup|check|test|lint|typecheck|resources|seed|validate-data|probe-storage|migrate|audit|bench-llm`
(`run|run-local|ingest|eval|experiment` exit 2 "not available yet").

## Open risks / deferred
1. 8B benchmark deferred → run from Claude Code CLI: `python scripts/tasks.py bench-llm --model llama3 --est-ram-gb 5.3`.
2. 3B model licence is research-only → Phase 7 bakeoff must include a permissive small model.
3. 3B failed the as-of version question → version/effective-date filtering must be done in retrieval code (P1/P3).
4. RAM reserve 2.0 GB provisional; public URL decision deferred until core complete.
5. qdrant-client 1.20.0 local-mode workaround; never use local `delete_collection` (Windows file leak).
6. 360 Total Security blocks assistant PowerShell → use Bash/Python.

## Next phase (1) — read only
`docs/phase_plans/01.md`, its spec refs, this file, `data/corpus_plan.csv` (P1 rows), `data/facts.yaml`,
`src/shank_assistant/core/`, `guardrails/egress.py`, `generation/llm_client.py`, `indexing/qdrant_local.py`.
