# ADR 0021 — Phase 5 hardening: structured scoring, label errata, post-hoc adjudication, stage diagnosis
Status: accepted (Phase 5 hardening pass, 2026-12-17). Amends ADR 0020 (evaluation and retrieval
sections only). Rollback point: git tag `p5-pre-hardening` (138d7f6) + `var/backup_p5_pre_hardening/`.

## Context
The first Phase 5 gate (ADR 0020) passed several checks with methods too weak to trust:
- SQL "accuracy" was substring presence, so an accidental match counted (G5-T030 summed amounts
  where the question asked for a count, and still "passed" because HYD leads both).
- Document answer labels were short tokens ("3", "10"), satisfied by "30" or "2023".
- Unanswerable labels had been checked by retrieval failure, not by searching the sources.
- The historical-label retrieval loss (R@5 0.958 → 0.917) was attributed to "equivalent new
  documents" after inspecting 23 cases, with no fixed rule and no stage-level evidence.
- 16 unchanged documents were re-published for an unknown reason.

## Decisions and alternatives
1. **Structured SQL scoring** (`evaluation/sql_eval.py`, `data/eval/sql_expectations_p5.yaml`).
   A case passes only if the parsed operation (dataset, aggregation, measure, grouping, filters,
   ranking, limit) matches the expectation AND the value/entity/id set/unit matches, with no leak.
   Every reference SQL reproduces its label from the DB (audited). Alt: compare generated SQL
   text (brittle: equivalent SQL differs) or result-only (rewards wrong operations that coincide,
   the T030 case). The legacy substring score is still reported for comparability.
2. **Count-vs-amount parser fix built on dev fixtures only.** A conftest fixture where the count
   leader and the amount leader differ ("most pending claims" → count; "highest total amount" →
   sum) plus a guard test that they differ. Alt: a rule tuned on G5-T030 (held-out; forbidden).
3. **Strict answer matching** (`metrics.strict_match`): numbers by value on whole tokens, text on
   word boundaries, listed units within 30 characters. Alt: LLM judge now (Phase 7 item; local
   judge not calibrated yet). Limitation (tested): the unit window may be satisfied by a
   neighbouring number's unit.
4. **Corrections as errata, never edits.** `golden_p5_errata_v1_2.yaml` (reason + source quote) →
   generated view `golden_p5_v1_2.yaml`; the frozen file and lock are untouched. Only one label
   changed (G5-D003, answerable: DOC-140 "Paternity leave: 10 days"), found by full-text search of
   all documents and tables for every unanswerable case, not by looking at system output.
5. **Post-hoc adjudication kept separate and labelled.** Equivalent evidence is credited only under
   a rule fixed before scoring (states the fact; readable by the persona; current or in force on
   the question date; authority ≥ the labelled document). It is a separate view
   (`regression_145_adjudicated.yaml`) and never called independent. Alt: overwrite historical
   labels (destroys comparability) or keep only historical labels (penalises correct evidence).
6. **Stage tracing in the retriever** (`HybridRetriever.trace_stages`, off by default; zero cost
   when off) and loss classification (`evaluation/stage_diagnosis.py`). Experiments were chosen
   from where evidence is lost, not from the original shortlist: candidate recall at 5/10/15 was
   measured before any reranker-pool experiment.
7. **Ingestion: governed metadata changes are not "unchanged"** (`ingestion/pipeline.governed_changes`).
   Same bytes with a changed ACL, classification, version link or owner are re-processed and
   re-approved, with an audit event listing the changed fields (not values). Alt: hash the
   metadata into the idempotence key (re-embeds on cosmetic changes) or leave as is (a stale ACL
   or `supersedes` survives, as DOC-168 showed).
8. **Temporal parser**: the noun "history" (as in "chat history") no longer switches on compare
   mode; only version-sense phrases do (G5-C011 had returned superseded DOC-152).

## Experiments (details `docs/experiments/exp_026.md`, `exp_027.md`)
- **A, reranker pool 10** (justified: 12/15 lost refs were pool truncation; recall@5 0.896 →
  @10 0.972; @15 = @10, so 15 not run). Historical labels: R@5 +0.017 [−0.025, +0.058] n.s.;
  adjudicated (primary): R@5 −0.004 n.s., MRR −0.002 n.s., multi-hop 5/11 → 5/11; reranker time
  roughly doubles (in-run p50 1.8 → 3.6 s). **Rejected.** On adjudicated labels the "truncated"
  references were mostly replaced by equivalent evidence, so a bigger pool buys nothing.
- **E1, pool 10 only for multi_hop/compare intents**: adjudicated R@5 ±0, multi-hop 4/11.
  **Rejected.**
- **E2, bounded decomposition for multi_hop/compare** (router sub-questions, one pass, ≤ 3
  retrievals, no corrective loop): adjudicated multi-hop 5/11 → 7/11, R@5 +0.008 (2 wins, 0
  losses), MRR −0.001 n.s.; dev multi-hop 8/17 → 10/17, R@5 +0.013, MRR −0.006 n.s. Balanced
  serving p95 **5.40 s** vs production 2.20 s (290 queries each). **Not selected as default**
  (same rule that rejected bounded adaptive: p95 budget 2 s). Shipped OFF
  (`adaptive.decompose_intents: []`), kept as the measured multi-hop lever for P7 answer-level
  testing and P9 latency work (e.g. parallel sub-question retrieval).
- **Not run, with reasons**: B (RRF), 0 fusion losses; C (BGE-M3) and D (fixed_256), only 3
  never-retrieved refs (a label limitation and a missing decomposition hop, not embedding or
  chunking failures). Also skipped by priority rule: embedding/chunking challengers go first
  when time is short.

## Consequences
- Production retrieval stays the Phase 3 baseline (no hardening experiment selected).
- Held-out disclosure: T030 and C011 defects were first observed on held-out cases. Their fixes
  were built on dev fixtures/unit tests, but their held-out results after the fix are not
  independent evidence. A supplementary unseen set is planned for Phase 7 (EVALUATION.md).
- Stage traces are ready for Phase 9 observability (per-stage ids, no text).

## Addendum (2026-12-17): corrective pass — clause routing and mixed orchestration
**Decision:** route at clause level (`sql/routing.py`), so rule vocabulary beats table words.
Mixed questions run SQL on the record clause and retrieval on the document clause, and name any
missing component. SQL refuses (`unsupported`) any query it cannot fully apply. Neither path
is ever a fallback for information the other path denied.
**Alternatives rejected:**
- an LLM router: non-deterministic, and costs a model call per question;
- keeping question-level routing with more cue words: this was the root cause.
**Trade-off:** G5-R072-style figures that are readable in a document but outside the user's SQL
scope are not answered in mixed questions (no cross-path recovery).
**Evidence:** EVALUATION.md "Application-level results"; frozen variations lock
`data/eval/routing_variations_p5.lock`.
