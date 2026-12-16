# Claude Code launch prompts — V4

Extract the complete pack into the project root. Keep the directory structure; the small `CLAUDE.md` is automatically loaded by Claude Code. The phase task sheets are detailed instructions, not text you need to paste into chat. A fresh session per phase saves context. Never approve multiple phases at once.

## V4.1 amendment (2026-12-16)
Every session also reads `docs/V4_1_AMENDMENT.md` (deadline budget, selective experimentation, deferrals). It is authoritative for execution strategy; CLAUDE.md points to it, so the launch prompts below need no change. 10B/10C are deferred until core completion.

## First session — paste exactly
```text
APPROVED, begin Phase 0.
Read CLAUDE.md, docs/MASTER_PROMPT.md and docs/phase_plans/00.md. Read only the spec sections referenced by that plan. Inspect the current repo and machine, then post a concise plan and implement Phase 0 only. Write documentation and tests alongside the work. Record exact results, decisions, limitations and PROJECT_STATE.md. Keep chat concise; do not paste giant outputs. Stop at the phase gate, with the report path and next approval needed. No paid services, large downloads without approval, or later phase work.
```

## Each next phase — substitute N
```text
APPROVED, begin Phase N.
Read CLAUDE.md, docs/PROJECT_STATE.md and docs/phase_plans/NN.md (00–09, 10A/10B/10C, 11). Read only the relevant spec sections and impacted code/tests/ADRs. Follow the phase plan, measure, test and document alongside implementation. Reuse prior artifacts/checkpoints; avoid loading unrelated corpus/logs. Update PROJECT_STATE.md and the phase report. Stop at this phase's gate; no later phase work.
```
Example: `APPROVED, begin Phase 3` corresponds to `03.md`. For attachments: `APPROVED, begin Phase 10A`; B and C need their own approvals. To defer optional stretch: `DEFER Phase 10B and 10C; record reasons. APPROVED, begin Phase 11.` Only after Phase 10A has passed.

## Resume interrupted work
```text
Resume the currently approved phase only. Read CLAUDE.md, docs/PROJECT_STATE.md, current phase plan and changed files/git diff. Continue from checkpoint; do not redo completed work unnecessarily. Verify results and update docs/state before stopping at the gate.
```

## Review a failed gate
```text
Do not begin the next phase. Fix the documented failing gate within the current approved phase using dev evidence; run relevant tests and update report/ADRs/state. Do not tune on held-out test or waive security. If blocked, state exact cause and realistic alternatives for my approval.
```

## What you review before approving
Read the phase report and linked ADRs; run the short reproduction commands; confirm actual tests and metrics rather than targets, no security leaks, limitations explained, next phase scope clear. Ask Claude to explain any feature using its feature inventory, ADR or code path instead of reloading the entire project. If a benchmark takes a long time, have Claude write a resumable script and run it yourself locally; resume after results exist. No automatic approval or simulated success.
