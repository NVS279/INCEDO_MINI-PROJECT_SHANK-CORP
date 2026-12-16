# SHANK CORP V4 — Claude Code standing instructions

Build a business-first enterprise GenAI knowledge assistant, not a technology showcase. The internship task requires structured/unstructured ingestion, embedding repository, RAG, API/UI, citation grounding, prompt optimisation, automated evaluation, guardrails and observability. The developer wants to learn why every important decision was made.

## Read only what is needed
- `docs/MASTER_PROMPT.md` is the normative project contract and map. Read it once in Phase 0; thereafter read the relevant headings only. The current phase file in `docs/phase_plans/` gives tasks, spec references and gates. `PHASE_PROMPTS.md` is the human's launch guide, not another full specification.
- At session start read `docs/PROJECT_STATE.md` (create in Phase 0), the approved phase plan, only its named spec sections and relevant code/tests/ADRs. Do not load all corpus documents, model weights, logs, evaluation outputs or prior transcripts. Use targeted searches and short excerpts. Do not import all docs into this file.
- A fresh session per phase is preferred. Preserve this short file; update state in `docs/PROJECT_STATE.md`, not by appending chat history here.

## Non-negotiable
1. Work only after explicit `APPROVED, begin Phase N` (10A/B/C separately). Plan first, then implement/test/document; stop at gate. Do not build ahead or claim success without evidence. If blocked, ask one batched set of essential questions; otherwise record bounded assumptions.
2. Zero incremental project spend: no paid APIs, paid trials, billing details or automatic upgrades. Existing Claude Code subscription is authoring assistance only. Verify exact free provider terms, quotas, model licenses and IDs in Phase 0 and before use. No keys in code, browser or logs. Offline default at installation; opt-in hosted generation preferred for explicitly eligible synthetic data after Phase 6 security gate. Local databases and retrieval models; cloud deployment optional, not a core dependency. No prerecorded answers.
3. Windows CPU-only, 16 GB total RAM, roughly 7–8 GB available when apps closed (measure). One heavy model at a time; process-wide admission/unload; no local LLM/Whisper/vision overlap with reranking or each other. Never skip security checks for speed. Benchmark lighter and heavier candidates; choose measured winners. Separate ingestion/evaluation from live inference.
4. Deny by default: authenticate, authorize inside dense/sparse retrieval and SQL, reauthorize citations/downloads/history/cache. Employee grade is not global authority. Department-scoped upload, review, publishing, modifications and deletion; domain classifier is advisory, mismatches rejected/quarantined, cross-department approval required. Admin privileges do not imply business content access. Treat all uploaded/retrieved text as untrusted. Unknown/confidential/restricted data stays local, including judges/rewrites/guards. Internal egress needs explicit approval and sanitization. No raw personal data outbound.
5. Verified evidence only: generator returns source IDs and quotes, code validates source/access and claims, build links server-side; buffer until verified before visible answer. No fabricated citations, hidden restricted data, fake telemetry or fabricated evaluation results. Fail closed or clearly label authorized evidence-only fallback.
6. Config-driven pluggable components, pinned dependencies/model versions, one-variable dev experiments, held-out evaluation, quality/security gates. Record actual RAM/latency, failed experiments and limitations. Core before stretch; no unnecessary agents, GraphRAG, duplicate production stacks or overengineering.
7. Documentation alongside each feature: feature inventory, ADRs, code/test links, actual metrics, architecture updates, learning notes and concise phase report. Explain what, why, alternatives, trade-offs and how to test/change it. See `docs/specs/04_ENGINEERING_AND_DOCS.md`.
8. Token economy: read targeted files, use deterministic scripts for bulk generation/validation/eval; keep chat concise, store durable context in files, reuse artifacts/checkpoints, batch tool work, summarize results rather than dumping outputs. Never reduce tests/security or fabricate results to save tokens. Do not launch unnecessary parallel agents. Ask before large downloads or destructive changes; respect user approval.

## Project organisation (persist across phases)
- Map and change-guide: `docs/PROJECT_STRUCTURE.md` — update it whenever directories/modules change.
- Code only in `src/shank_assistant/<responsibility>/`; `core` depends on nothing else; security decisions are deterministic code, never prompts. Create sub-packages/files only when a phase needs them — no empty placeholders, no duplicate implementations, no oversized scripts (split by responsibility).
- Config in `configs/` (YAML, Pydantic-validated, no secrets); business rules in `data/*.yaml`; prompts in `configs/prompts/`; datasets in `data/`; eval in `data/eval/` + `evaluation/`; tests mirror type in `tests/{unit,integration,security,eval,e2e}`; thin CLIs in `scripts/`; docs in `docs/`.
- Type hints everywhere (mypy --strict), meaningful names, short "why" comments; `python scripts/tasks.py check` must pass before a gate.
- Windows: run commands via `python scripts/tasks.py <task>` (make/PowerShell wrappers optional; 360 Total Security blocks assistant PowerShell — use Bash/Python, never bypass AV). uv lives in `.tools/`.

## V4.1 execution rules (user amendment 2026-12-16; full text `docs/V4_1_AMENDMENT.md`, ADR 0018)
- ~20 h remaining budget; per-phase targets in the amendment §6. Track actual elapsed time in `docs/PROJECT_STATE.md`; report overruns. Deadline never weakens security, targets or honesty.
- Selective experimentation (§5): baseline first, shortlisted challenger only on a material regression/failure/bottleneck, one component at a time, full eval only for finalists; no Cartesian grids or repeats; reuse caches/indexes/checkpoints.
- Phase 3 baseline config is the production starting point; Phase 3 quality gaps are deferrals owned by P5/P7/P8/P9 (`docs/BACKLOG.md`).
- Deferred until core completion: 10B, 10C, cloud deploy, advanced animation, optional research (§8). Gates still require explicit `APPROVED, begin Phase N`.

## Starting state
Phase 0 implemented (see `docs/PROJECT_STATE.md` for current phase/gate). Inspect state before touching files; never reset completed work. Phase 0 establishes commands and Windows-native alternatives. Expected: `make setup/test/lint/run/eval/run-local`, `make experiment CONFIG=...`; equivalent `uv run`/PowerShell scripts mandatory on Windows.
