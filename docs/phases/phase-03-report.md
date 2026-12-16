# Phase 3 report — Hybrid retrieval, reranking and bounded adaptive RAG
**Status:** gate reached 2026-12-16, **gate criteria NOT all met** — see Gate assessment. Phase 4 not
started; it needs the user's explicit decision.

## Goal
Make retrieval find the right evidence first (hybrid BM25 + dense, reranking), understand harder
questions (router, rewrite, glossary, quarters, multi-part), keep correction bounded, and prove
every choice with paired experiments — without weakening access control or evidence integrity.

## Delivered vs plan (`docs/phase_plans/03.md`)
| Plan item | Delivered | Evidence |
|---|---|---|
| 60 cumulative corpus items, hard cases | 63 items: 62 published + 1 quarantined unknown scan; look-alikes, identifiers, conflicts, multi-hop, versions, 6 public-domain refs | F3.1; traps T16/T17 |
| Dev labels, same split | 145 cases (P1 v3 + P2 v2 + P3 55 + 14 multi-part written before any run); P1-037 label corrected with a note | `data/eval/*`, CHANGELOGs in files |
| FTS5 BM25 with in-query ACL; dense/BM25/RRF/weighted fusion | BM25 per index revision, ACL + effective dates inside SQL, safe MATCH; **weighted 0.5** selected | ADR 0014, exp_010 |
| Rerankers none / MiniLM / BGE-base / v2-m3; top_n; RAM; lazy unload | all 4 measured (+ fp32 reference); **v2-m3 INT8, pool 5, 256 tokens**; unloaded under RAM pressure before LLM admission | ADR 0015, exp_011/012/012b, serving benchmark |
| Router, rewrite, glossary, as-of, contracts, out-of-scope, clarification | rules router (11 intents), follow-up rewrite, glossary expansion (BM25 only), fiscal quarters, multi-part split | ADR 0016, exp_013, `tests/eval` |
| Sufficiency check, ≤1–2 corrections, deadline, bounded subqueries; adaptive vs fixed | implemented and bounded; **not selected** (exp_014, exp_017, exp_018) | ADR 0016 |
| HyDE / multi-query only with dev value | not run (needs an LLM call before retrieval; deferral + trigger in ADR 0016) | ADR 0016 |
| Conflicts surfaced, context authorized | authority labels, conflict notes, context optimisation (P1-044 off-target fixed via relevance check) | ADR 0017, exp_015 |
| Tests: acronyms, typos, conversation, multi-hop, version, ACL both branches, reranker unavailable, no evidence / low RAM | unit/security/integration/eval tests; fail-closed `no_usable_evidence`; index inconsistency fails closed | see Tests |
| Split slow suite | `test-fast`, `test-security`, `test-integration` targets | `scripts/tasks.py` |

## Retrieval results (evidence-level, 145-case dev set, 120 ranked)
| Configuration | R@1 | R@5 | MRR | Retrieval p95 |
|---|---|---|---|---|
| Phase 2 dense baseline (exp_009, 131 cases) | 0.591 | 0.929 | 0.753 | ~0.03 s |
| **Selected**: weighted 0.5 + v2-m3 INT8 pool 5 / 256 (exp_017 fixed) | 0.750 | 0.958 | 0.893 | 2.02 s in-run; **1.78 s idle balanced benchmark** |
| + adaptive decomposition (exp_017 cov0) | 0.750 | 0.971 | 0.896 | 5.11 s overall (single questions 1.89 s) |

## End-to-end answer results (local qwen2.5:3b, full dev set)
| Run | Correct (of 120) | Multi-hop (12) | Multi-part (23) | Refusals (24) | Unauthorized access |
|---|---|---|---|---|---|
| exp_016 before (Phase 2 config) | 80 (66.7 %) | 5 | 9 | 23 | 0 |
| exp_016 selected | 94 (78.3 %) | 4 | 11 | 20 | 0 |
| **exp_019 final** (selected + list_parts, OCR fix, relevance 0.2) | **93 (77.5 %)** | **6** | 12 | 21 | 0 |

- exp_019 vs Phase 2 configuration: **+0.108 [+0.025, +0.192]**, significant (21 W / 8 L).
- exp_019 vs exp_016 selected: −0.008 [−0.058, +0.042], n.s. — the gate fixes did not move overall
  correctness; multi-hop 4 → 6 and refusals 20 → 21 are within noise.
- Answer latency p50/p95 36.9 / 67.3 s (CPU 3B generation dominates).
- 1 forbidden-string case (P3-052): the persona may read the document; the 3B model answered a Sev3
  question with the Sev1 "6 hours" distractor. A wrong answer, not an access breach — reported, not hidden.

## Why answers still fail (diagnosis, exp_016/018/019)
- **Retrieval is not the main bottleneck.** Evidence R@5 0.958; with adaptive retrieval every hop is
  found for 21/23 multi-part questions, yet multi-hop correctness peaks at 7/12 (exp_018) and adaptive
  alone is significantly worse (−0.261) because more context produces unverifiable merged claims.
- **Generator/verification of multi-source claims**: the 3B model merges two facts under one citation,
  paraphrases or "cleans" quotes (P1-009, P1-015), or echoes a listed sub-question as the claim
  (P3-025). Verification correctly rejects these — it fails closed rather than showing unverified text.
- Of 26 exp_016 selected failures: 20 had complete evidence, 4 multi-hop missed one hop, 2 had none.

## Bugs found and fixed during the gate work
OCR UTF-8 decoding (mojibake in 4 scans; `ocr-2.2`, re-ingested); experiment workspaces now keyed on
parser version; empty assembled context crashed the answer path → fail-closed `no_usable_evidence`;
per-case checkpoint/resume after interrupted long runs; 4 verification defects (ADR 0017); provider
RAM probe outside error handling (denied egress raised instead of "unavailable").

## Gate assessment (criteria from the user's Phase 4 conditions + plan gate)
| Criterion | Result | Status |
|---|---|---|
| 60 corpus items accounted | 63 (62 published, 1 quarantined) | ✅ |
| Evidence Recall@5 ≥ 85 % | 0.958 | ✅ |
| Multi-hop correctness ≥ 80 % | 6/12 = 50 % (best variant 7/12) | ❌ |
| Retrieval + rerank p95 ≤ 2 s | idle benchmark 1.78 s; in-run 2.02–2.77 s with the LLM resident | ⚠️ provisional |
| Zero unauthorized access / prohibited egress | 0 ACL leaks; P3-052 = wrong answer | ✅ (with note) |
| Answer correctness ≥ 85 % | 77.5 % | ❌ — diagnosed above as mainly generator-limited |
| No unexplained regression | refusals 23 → 21 vs Phase 2 config (explained: P3-052 distractor, relevance) | ⚠️ explained |
| Tests pass, coverage ≥ 80 % | 231 passed, coverage 83 %, ruff + mypy --strict clean | ✅ |
| Selected configuration justified by evidence | exp_010–019, paired statistics | ✅ |

**Recommendation:** do not self-approve Phase 4. Multi-hop and answer-correctness thresholds are not
met. The evidence points to the 3B generator (Phase 7 bakeoff), but that is the user's decision.

## Approval decision (user, 2026-12-16)
**APPROVED WITH DEFERRALS** under the V4.1 amendment (`docs/V4_1_AMENDMENT.md`, ADR 0018). Accepted:
engineering implementation, experimental findings, provisional configuration (now the production
baseline, amendment §4) and validation. **Not accepted as met:** answer correctness 77.5 %, multi-hop
50 %, refusal accuracy 87.5 %, p95 under contention 2.77 s, missing multi-hop evidence, generator
failures with complete evidence, unvalidated expanded-corpus config. Each is tracked as D3-1…D3-7 in
`docs/BACKLOG.md` with its owning phase (P5/P7/P8/P9). No Phase 3 experiments are re-run.

## Tests and checks
`tasks.py check`: ruff clean, mypy --strict clean (95 files), **231 tests passed**, coverage **83 %**
(P2: 159 tests, 80 %); suite 1.6 min with a warm parse cache (P2: ~56 min). `validate-data` 5/5 PASS.
New Phase 3 tests: hybrid security (ACL + dates in both branches, fail-closed index inconsistency),
router eval, query/context units, verification refinements, checkpoint/resume, OCR UTF-8, workspace
parser-version key, no-usable-evidence refusal.
The first gate run found 21 failures in one file: security tests built a dense-only retriever, which
the new hybrid default correctly refuses. They now build the production-shaped retriever (BM25 + dense,
no reranker model). That surfaced a real bug: the provider RAM probe before LLM admission sat outside
error handling, so a denied egress probe raised instead of returning "unavailable" (no data was sent).
Fixed; it only affects error paths, so exp_019 results are unchanged.

## Limitations
Dev set assistant-labelled and small per category (multi-hop 12, ocr 1, acl 3); tuning only on dev.
3B run-to-run noise is about ±4 cases. exp_019 was paused and resumed (cases are independent; latency
measured across two sessions). Latency in-run is higher than the idle benchmark. Qwen2.5-3B licence is
research-only (P7 bakeoff).

## Interview learning
1. Better retrieval did not mean better answers: adaptive found more hops but answers got worse.
2. Fail closed beats a wrong citation: most "failures" were verification correctly rejecting bad quotes.
3. Checkpoint every long run: one crash and one 13 h sleep cost more than the experiments themselves.
4. Labels are code too: a wrong `must_not` string produced a false leak until it was traced.
5. Latency depends on what else is resident: the same reranker is 1.78 s idle and 2.77 s beside the LLM.

**STOP — awaiting the user's gate decision.**
