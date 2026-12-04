# Phase 0 report — Foundation, requirements and feasibility
**Status:** gate reached (all feasible criteria met; 8B benchmark deferred), awaiting approval · **Date:** 2026-12-04 (updated after model smoke + fixes)

## Delivered vs planned (phase_plans/00.md)
| # | Planned | Delivered | Notes |
|---|---|---|---|
| 1 | Inspect repo/machine; `check_resources.py`; smoke-test 3B/4B and 7B/8B local models; provisional answer model | ✅ 3B measured (2 runs); provisional dev model `qwen2.5:3b-instruct`; ⏸ 8B deferred | 8B refused by admission lock before loading (6.66 GB free < 7.30 GB needed) — user-approved deferral to Claude Code CLI session |
| 2 | Python project, configs, plugins, request IDs/errors, SQLite WAL/Alembic, FTS5/Qdrant smoke, resource lock, commands, CI/lint/type/security/license, `.env.example`, gitignore | All ✅ | CI workflow defined but not executed (no remote). gitleaks CI-only |
| 3 | Company bible/facts, 500-employee distribution/roles/teams, seeds, schemas/IDs, owner taxonomy + ACL/egress/approval rules, 180 manifest plan, traps; validate | All ✅ | Non-Finance counts documented in DATA_GOVERNANCE |
| 4 | Traceability, architecture, threat model, governance, responsible AI, resource/deployment ADR; ask about URL | All ✅; URL question asked at gate | |
| 5 | Verify Gemini/Groq/OpenRouter terms; gateway contract; egress unit tests; offline denies all; registry | ✅ (with flagged gaps) | All hosted disabled; no probes made |
| 6 | State, features, ADRs, runbook, learning notes, report | ✅ | |

## Design decisions (ADRs)
0001 local-first/zero-cost/deployment deferred · 0002 stack/storage/tooling · 0003 authority model ·
0004 egress + gateway · 0005 admission lock · 0006 deterministic synthetic data.

## Tests and verification (exact commands, 2026-12-04)
| Command | Result |
|---|---|
| `python scripts/tasks.py lint` | All checks passed |
| `python scripts/tasks.py typecheck` | mypy --strict: no issues in 23 files |
| `python scripts/tasks.py test` | **53 passed**, 0 failed, 0 skipped, **0 warnings** (ResourceWarning now an error); coverage 91% (901 stmts) |
| `python scripts/tasks.py validate-data` | 5/5 sections PASS (facts, registry+authority, master data, corpus plan, plan file) |
| `python scripts/tasks.py probe-storage` | WAL ✓, FTS5 hits [d3,d1] ✓, Qdrant filtered [1,3] ✓, Alembic up/down ✓ |
| `python scripts/tasks.py audit` | pip-audit: initially 1 advisory (pytest 8.4.2, PYSEC-2026-1845) → upgraded to 9.2.0 → "No known vulnerabilities found"; licences: no GPL/AGPL |
| `python scripts/tasks.py resources` | 6.15/15.72 GB available; 10C/12T; 196 GB free |
Coverage gap: `structured/validation.py` 74% (many negative branches not individually exercised).
Warning fix: the 2× "unclosed database" came from qdrant-client 1.20.0 local mode — (a) an unclosed
`:memory:` probe connection, (b) `delete_collection` leaving the collection's SQLite open, which on
Windows silently left files behind after `rmtree(ignore_errors=True)`. Fixed via
`indexing/qdrant_local.py` + no local delete; regression test added. Enabling warnings-as-errors then
exposed a socket leak in one of our own tests, also fixed.

## Benchmarks
Local LLM smoke (10 grounded prompts, num_ctx 2048, temperature 0, CPU only):
| Model | Runs | Score | Cold load | p50 / max latency | Gen speed (median, range) | Peak Ollama RSS | Min system avail | Stability |
|---|---|---|---|---|---|---|---|---|
| qwen2.5:3b-instruct Q4_K_M | 2 | 9/10, 9/10 | 4.8 / 5.2 s | 2.65–2.83 s / 11.1 s | 12.9–13.3 tok/s (12.1–16.6) | 2.02 GB* | 4.58 GB | Identical failure (S09 as-of version question); no errors; unloaded cleanly |
| llama3 8B | 0 | — | — | — | — | — | — | Refused by admission lock (need 7.30 GB, have 6.66 GB) → deferred |
*Run 1 RSS invalid (sampler missed the `llama-server.exe` child; fixed before run 2). Instruction-following: all answers one sentence, refusals used the exact required phrase.
Provisional selection: qwen2.5:3b-instruct for development only (research licence; Phase 7 bakeoff decides).
Retrieval/latency: N/A in Phase 0.
Storage probe timings (single run, informational): FTS5 132 ms, Qdrant embedded 152 ms incl. setup.

## Security / privacy review
Offline mode verified to deny every external destination for all classifications; restricted
canary never reaches the mock transport; ticketless HTTP refused; whole test suite blocks
non-loopback sockets; hosted mode rejected by config validator before the gate. No keys exist;
`.env` ignored. Residual: PII/secret scanner not implemented (gate rule requires `payload_scan_passed`, so
public egress is impossible until it exists).

## Edge cases handled
Unknown/unrecognised classification → UNKNOWN; empty classification list → UNKNOWN; duplicate
employee name (intentional); reporting-cycle and forged-head-role detection; stale plan file detection;
Windows SQLite file lock after migrations (fixed).

## Known limitations / debt
Answer model provisional (3B, research licence; 8B unmeasured); RAM reserve provisional; provider facts partly unverified (Groq agreement,
Gemini per-model quotas) — all hosted disabled, none excluded; CI not executed; generated data determinism guaranteed
per Python version only.

## What to learn
- Deny-by-default and fail-closed labelling (UNKNOWN strongest).
- One exit door: central egress policy at the transport layer.
- Grade ≠ authority; classifier is advisory.
- Admission control prevents RAM thrash on 16 GB.
- Determinism (seeds + validators) makes data and evaluation reproducible.

**Quiz:** (1) Why is OpenRouter disabled? (2) What happens if a new adapter forgets to call the egress
policy? (3) Why can the Services Head not publish a Finance document even if the classifier says "Operations"?

## Reproduce
```
python scripts/tasks.py setup
python scripts/tasks.py check
python scripts/tasks.py seed
python scripts/tasks.py probe-storage
python scripts/tasks.py resources
```

## Next phase
Phase 1 (20 documents + offline walking skeleton) after `APPROVED, begin Phase 1` and the gate questions.

## Unmet / deferred items and impact on Phase 1
| Item | Status | Blocks Phase 1? |
|---|---|---|
| 8B (llama3) smoke benchmark | Deferred (unsafe RAM in Desktop session); run from CLI | **No** — Phase 1 walking skeleton can use the measured 3B model; 8B needed as reference by Phase 7 |
| Hosted provider eligibility | Disabled, re-verify in Phase 6 | No (offline core) |
| Public URL decision | Deferred by user until core complete | No |
| CI execution / gitleaks | Defined, not run (no remote; no push by instruction) | No |
| RAM reserve (2.0 GB) | Provisional; measure in Phase 1 | No |
