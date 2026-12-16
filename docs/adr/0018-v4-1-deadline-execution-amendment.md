# ADR 0018 — V4.1 deadline-driven execution and selective experimentation
Status: accepted (user decision 2026-12-16, start of Phase 4). Full rules: `docs/V4_1_AMENDMENT.md`.

## Context
Phase 3 delivered strong retrieval (R@5 0.958) but answers stayed below target (77.5 % correctness,
multi-hop 50 %, refusals 87.5 %), and its research-style process (exp_002–019, one with a 13 h
pause) consumed most of the schedule. A ~2-day deadline (~20 h execution) remains for Phases 4–11.

## Alternatives
1. **Continue V4 as written** (full candidate re-runs in P5, factorial bakeoffs in P7). + maximal
   evidence; − cannot fit 20 h; product (UI, auth, SQL, guardrails) would be unfinished.
2. **Lower targets / drop hard cases** to declare success. Rejected: dishonest; violates V4 rule 5.
3. **Selected: keep every target and security rule; change *how* we experiment** — Phase 3 config
   is the baseline, one shortlisted challenger per component, challengers only on a measured
   problem, full evaluation for finalists only; per-phase time budgets; optional stretch deferred.

## Consequences
+ Time goes to the diagnosed bottleneck (generation, P7) and to required product features.
− Some Phase 2/3 "pending larger-corpus re-evaluation" candidates may never be re-run; they are
recorded as deferred comparisons, not as losers. Statistical insignificance is not equivalence.
− Targets may end unmet; they are then reported as unmet/unverified, never relaxed.

## How to change
A later user decision can restore any deferred experiment; the shortlist lives in §4 of the
amendment and the experiment harness (`scripts/run_experiment.py`) is unchanged.

## Plain language
We keep the finish line and the safety rules, but stop testing every possible part and test only
the parts that are actually causing problems.
