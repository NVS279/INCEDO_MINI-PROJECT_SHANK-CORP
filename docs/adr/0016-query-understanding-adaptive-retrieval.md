# ADR 0016 — Rules-first query understanding and bounded adaptive/corrective retrieval
Status: accepted (Phase 3).
V4.1 (2026-12-16): bounded adaptive is the shortlisted challenger, reassessed selectively in P7 only if stronger generation shows value (D3-5, ADR 0018).

## Context
The brief asks for routing, standalone rewriting of follow-ups, glossary handling, temporal and
fiscal-year handling, decomposition for multi-hop and comparison questions, sufficiency checks,
bounded corrective retrieval and abstention. On a CPU laptop an extra LLM call costs 10–30 s and
loads a second heavy model, and a model-written rewrite can silently change the user, the dates or
the permissions a question is about. Security decisions must be code, never prompts.

## Decision
* **Router = ordered regex rules** (`query/router.py`, 11 intents). First match wins, and the
  matched rule name is logged (`RouteDecision.rule`), so any routing is explainable. Non-retrieval
  intents never reach retrieval or the model: chit-chat gets a static reply; ambiguous gets a
  clarifying question; out-of-scope, action-draft and attachment get honest "not available"
  replies (no fake action). `sensitive` still retrieves under the normal ACL; only the route is
  audited.
* **Follow-up rewrite without an LLM** (`query/rewrite.py`): slot substitution (grade, office,
  plan, severity, priority, role, FY/quarter, month, same-prefix codes), then pronoun → previous
  object phrase, then an anchored fallback. Inputs are only the SAME user's earlier questions
  (never assistant answers). Guard: every identifier the user typed must survive, or the original
  text is used. A date typed in the current turn always wins over history.
* **Identity, authorization and dates are never in the plan.** `QueryPlan` holds text only; the
  retriever receives the trusted `UserContext` separately, so rewrites, expansions, subqueries and
  corrective queries are authorized exactly like the first query (tests:
  `test_follow_up_history_cannot_change_identity_or_access`, adaptive ACL tests).
* **Glossary expansion** (43 terms) adds definitions to the BM25 branch only.
* **Temporal parsing** covers dates, months, FY ranges, fiscal quarters ("Q1 FY2026-27" →
  2026-04-01..06-30) and relative years ("last fiscal year").
* **Adaptive retrieval** (`retrieval/adaptive.py`, off/on by config): at most 3 subqueries (one
  level, no recursion), round-robin merge so every hop is represented, then at most
  `max_corrective_attempts` (≤ 2) rule-chosen corrections (explicit cross-reference → bridge
  identifier → change-history widening for a past date → uncovered terms only) inside a deadline.
  Sufficiency = key-term coverage of the question by the evidence (+ best rerank score when a
  reranker ran); thresholds come from the dev set (exp_014), not a raw vector-similarity cut-off.
* **Multi-query and HyDE: not implemented.** Both need an LLM call before retrieval (10–30 s on
  this CPU, a second heavy-model admission) and HyDE embeds invented text. Retrieval misses left
  after hybrid + rerank are few (see exp_011/014); deterministic decomposition covers the
  multi-part questions. Re-evaluate only if Phase 5's larger corpus shows a retrieval gap that
  decomposition cannot close.

## Evidence
Router: 42/42 on `data/eval/router_p3.yaml`, all 11 intents (in-sample: the labels were written by
the rule author; Phase 7 adds a held-out check). Retrieval and answer effects: exp_013 (query
ablations), exp_014 (adaptive on/off, sufficiency calibration), exp_016 (integrated); numbers in
docs/EXPERIMENTS.md and the Phase 3 report.

## Alternatives rejected
LLM router or rewriter (latency, second model, can alter identity or dates); agent loops
(unbounded cost, hard to audit); GraphRAG (not justified by the corpus size).
