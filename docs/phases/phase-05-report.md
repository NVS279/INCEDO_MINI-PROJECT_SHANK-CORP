# Phase 5 report — secure NL→SQL, table citations, 180-item corpus, frozen 200-case evaluation
Status: **hardening pass done; gate reached again 2026-12-17; awaiting user approval.** The
hardening section at the end supersedes earlier statements where they differ (marked ⚠).
Original status: gate reached 2026-12-17. Plan `docs/phase_plans/05.md` (+ the two
clarification messages and the six accepted assumptions), V4.1 §5. ADR 0020.
Elapsed: **≈ 2.4 h active** of the 3 h planning target. Two sessions: 22:44–00:05 and 11:15–12:15 IST.
Wall clock was 13.5 h, including ≈ 11 h idle (usage limit, then waiting for the user).

## Delivered vs plan (in the clarified priority order)
| # | Item | Delivered |
|---|---|---|
| 1 | Planning, family separation, held-out integrity | ✅ evidence families (`families_p5.yaml`), `golden.split_integrity`, result-blind reuse (F5.4) |
| 2 | NL→SQL, table citations, security tests | ✅ F5.1, F5.2. Template parser + sandbox; `[Dn]` citations re-executed under the current scope; XLSX/PPTX citation correctness + authorization tests; PDF/Word/HTML citation tests unchanged and passing |
| 3 | Corpus expansion + lifecycle/version workflows | ✅ F5.3: 180 items (P5 +117); versioned pairs with `supersedes` links; 8 more public-domain references (20 external in total); 0 near-duplicates |
| 4 | Complete and freeze 200 cases | ✅ `golden_p5.yaml` v1.1 + lock; 40-case judge-calibration pack for the user (P7) |
| 5 | Re-index, retrieval regression, missing-hop study | ✅ exp_020/021/022, serving benchmark, ADR 0020 diagnosis |
| 6 | Challengers only if justified | ✅ 3 one-variable challengers for 2 measured triggers (exp_024/025); **none selected** |
| 7 | Integration tests, docs, checkpoint | ✅ below; local commit only, nothing pushed |

## Counts
- **Corpus:** 180 items: P1 20, P2 20, P3 23, P5 117.
  - Formats: pdf 50, docx 30, xlsx 25, csv 20, html 15, pptx 15, scan 15, text 10.
  - Classification: internal 99, confidential 34, public 27, restricted 18, unknown 2.
  - Ingestion: 178 published; DOC-097 and DOC-117 quarantined as planned (`unknown_classification`).
  - Index: `chunks_8b119cdc8c7f`, 2,009 chunks.
  - P1–P4 documents are byte-identical to Phase 4.
- **External references:** P5 added 8 (NIST ×4, DOL ×2, FTC ×2), all public domain (17 U.S.C. 105), about 2.8 MB downloaded.
  - URL, retrieval date, licence and sha256 are recorded in `data/external_sources.yaml`.
  - cisa.gov and fcc.gov returned 403; two FTC URLs returned 404. I replaced them with other public-domain pages and attempted no workaround.
- **Business data:** 10 datasets in `var/business.sqlite`, snapshot `BIZ-<hash>`.
  - The tables were aligned to the published DOC-038 refresh counts and DOC-043 H1 SLA totals.
  - Documents and SQL agree (tested).
- **Golden set:** 200 cases.

  | Category | dev | test | confirm |
  |---|---|---|---|
  | single_doc | 30 | 15 | 5 |
  | multi_hop | 18 | 9 | 3 |
  | sql | 15 | 8 | 2 |
  | version_conflict | 15 | 7 | 3 |
  | unanswerable | 12 | 6 | 2 |
  | acl | 15 | 8 | 2 |
  | conversational | 9 | 4 | 2 |
  | mixed | 6 | 3 | 1 |

  - Dev = 87 reused exposed cases + 33 new. Test and confirm are all new (80).

## Split integrity
- Every evidence family belongs to exactly one split (checked by code, and a negative test proves a leak is detected).
- Reused cases are dev-only, chosen by sha256(id) order, never by past score.
- Held-out cases were written before any system run on them.
- The 145 exposed cases remain the regression suite.
  - 3 label changes are recorded in `revalidation_p5.yaml`: P1-012, P1-044, P3-050.
  - Historical and revalidated labels are scored separately.
- Freeze v1.1 has 3 label errata, all fixed before any held-out run:
  - D020 96.7 → 96.65 (found by the first dev SQL run);
  - T027 6.1 → 6.07 and T031 "it" → 6307250 (found by a label audit against the DB, no system run).
- Limitation (accepted assumption 5): questions and corpus are both assistant-written. Labels are assistant-validated, **not human-approved**.

## Retrieval (evidence-level, retrieval-only; correctness and faithfulness are Phase 7 items)
| Set | R@1 | R@5 | MRR | Multi-hop all hops in top 5 |
|---|---|---|---|---|
| 145 historical labels, Phase 3 reference on 63 items (exp_017) | 0.750 | 0.958 | 0.893 | 7/11 |
| 145 historical labels, same baseline on 180 items (exp_020) | 0.625 | 0.917 | 0.809 | 3/11 |
| 145 revalidated labels (exp_021) | 0.626 | 0.919 | 0.809 | — |
| P5 dev 120 (exp_024 baseline) | 0.601 | 0.880 | 0.798 | 7/16 |
| **P5 held-out test + confirm (exp_023, shipped baseline)** | **0.763** | **0.956** | **0.905** | **11/12** |

- **Historical comparability vs current correctness.** The regression on the historical labels is real and reported as such.
  - ⚠ Original claim "22 of 23 rank losses are equivalent" was based on inspection without a fixed rule. The hardening adjudication of all 26 rank-loss cases found **18 equivalent**, 3 partially sufficient, 1 irrelevant, 4 missing required evidence.
  - Historical labels were not widened. Answer-level scoring in Phase 7 decides whether these are errors.
- **Evidence R@5 target (≥ 85%):** met on held-out (0.956) and on dev (0.880). The held-out set had 0 leaks.
- **One version-selection miss:** G5-C011 retrieved the superseded DOC-152 in its top 5.
- **Missing-hop study (D3-2/D3-5):** missing hops come from one document filling the 5-item reranker pool (DOC-043 ×3, DOC-085 ×4), plus new documents restating the first hop.
- **Challengers (dev, one variable each, paired bootstrap):**
  - A new per-document cap (2 per document) raised multi-hop to 9/16 with no significant loss on dev. On the 145-case regression it lost R@5 −0.038 [−0.079, 0.000], 2 wins / 6 losses → **rejected**. It ships off; code and tests are kept.
  - Bounded adaptive: multi-hop 9/16, but p95 5.1 s → rejected.
  - MiniLM pool 10: multi-hop 10/16, but MRR −0.079 and top-1 −0.101, both significant → rejected as primary.
- **Held-out run count, disclosed:** the held-out set was run **twice**.
  - Run 1 used the cap, which was still the provisional production setting (R@5 0.921).
  - The cap was then reverted because of the 145-case regression, which is not held-out data.
  - Run 2 is the pre-registered Phase 3 baseline that ships. No setting was chosen from held-out results.
- **Serving latency** (balanced benchmark, 290 queries per configuration):
  - production reranker p50/p95 **1.48 / 2.25 s** (Phase 3: 1.78 s p95 on 581 chunks). That is **above the 2 s target** (D3-4, owner P9).
  - MiniLM pool 10: 0.58 / 0.81 s, with the quality loss above.
- **Index revision:** the experiments ran on index revision `chunks_b229c76d6921`. A DOC-053 date-line fix (below) produced `chunks_8b119cdc8c7f`. No case cites DOC-053, and the frozen set re-validated.

## SQL results (`scripts/eval_sql.py`, deterministic)
- **Dev:** 14/21 at first, 21/21 after three parser fixes found on dev cases: clause scoping for mixed questions, plurals, and order-free multi-word values.
- **Held-out:** test 11/11 and confirm 3/3, run once.
- **Overall:** 0 leaks; denied and partial-scope cases are refused with no numbers. **SQL target ≥ 90% met.**
- **Caveat:** G5-T030 ranked offices by amount instead of count, and passed only because HYD leads both. ⚠ Fixed in hardening; under structured scoring the original parser was dev 20/21, test 10/11 (see Hardening).

## Citation and security tests
- `tasks.py check`: ruff clean, mypy --strict clean (117 files), **328 passed** (P4: 250), coverage **85%** (P4: 84%).
- Frontend vitest **14 passed** (7 new table-citation tests).
- **New Phase 5 tests:**
  - `test_sql_access.py` (14): row/field scopes, partial-scope denial, grants vs grade/admin, restricted columns;
  - `test_sql_validator.py` (5): AST allowlist, forced LIMIT, joins/length;
  - `test_table_citations.py` (7): SQL citation re-execution and owner scoping, XLSX cell highlight, PPTX slide location, spreadsheet/slide authorization;
  - `test_business_data.py` (5), `test_corpus_p5.py` (5), `test_golden_p5.py` (4), `test_nl2sql_clauses.py` (10), `test_retrieval_diversify.py` (2).
- **Zero unauthorized access** in every retrieval run and the SQL evaluation.
- No egress added; hosted providers stay disabled until the Phase 6 gates.
- **Gate check found a real bug in my corpus commit,** now fixed:
  - POL-OPS-CSLA was registered twice;
  - DOC-053's text said 1 April 2026 against the registry's 2025-04-01.

  Fix: the duplicate was removed and DOC-053 regenerated and re-ingested alone (audit chain OK, 2,161 events).

## Shortfalls (targets unchanged; owners in BACKLOG)
- Historical-label retrieval regression: R@5 0.958 → 0.917, MRR 0.893 → 0.809. Reported, not explained away.
- Serving p95 2.25 s > 2 s (P9).
- Multi-hop evidence on the comparable set: 3/11 (P7 selective reassessment).
- Answer correctness, multi-hop correctness, faithfulness, citation accuracy/completeness, refusal, injection and guard false positives are **not measured in Phase 5**. They are Phase 7/8 items, per the clarifications; Phase 3 values remain the latest.
- Moved P5 → P7 (not in the Phase 5 instruction scope): claim–question entity check (P3-052) and claim-form check (P3-025).
- ⚠ 16 unchanged documents re-published: cause found in hardening (OCR logic version change, intended); a related real defect was fixed.
- Judge-calibration pack: **awaits your review** in P7. No human approval is claimed.

## Remaining budget (V4.1)
- Used ≈ 0.8 h (V4.1 + P4) + 2.4 h (P5) = **3.2 h of 20 h → ≈ 16.8 h left**.
- Phase 5 came in ≈ 0.6 h under its 3 h target. Contingency is unchanged at about 2.7 h; the 0.6 h saving is not yet added to it.

## Learning
`docs/LEARNING_NOTES.md` → Phase 5 (5 points, 3 quiz questions).

## Reproduce
```
python scripts/tasks.py business-db
python scripts/tasks.py corpus ; python scripts/tasks.py ingest      # API stopped first
python scripts/build_golden_p5.py --verify
python scripts/eval_sql.py --split dev
python scripts/run_experiment.py configs/experiments/exp_022_p5_primary.yaml --mode retrieval
python scripts/bench_serving.py configs/experiments/serving_latency_p5.yaml
python scripts/tasks.py check ; python scripts/tasks.py ui-test
```

## Next
Phase 6 (real authentication and sessions, rate limiting, ingestion through the API, hosted-provider gates) after explicit `APPROVED, begin Phase 6`.


## Hardening pass (2026-12-17, ADR 0021)
Claims are tagged **[I]** implemented, **[M]** measured, **[Inf]** inferred, **[U]** unverified.

1. **Time** [M]: 12:29 to 14:20 IST, **≈ 1.9 h** against a 2.5 h budget. No extension was used. Most wall time was spent on model-bound runs (one heavy model at a time).
2. **Label corrections** [I]: errata v1.2 (`golden_p5_errata_v1_2.yaml`), applied to a generated view (`golden_p5_v1_2.yaml`). The frozen file and lock are untouched.
   - One label changed: G5-D003 (dev) is answerable. DOC-140 says "Paternity leave: 10 days", reached via DOC-137.
   - Units were added for 53 weak numeric labels.
   - The new view counts dev multi_hop 19 vs a plan of 18, and dev unanswerable 11 vs 12 (reported as notes).
   - Post-hoc adjudication of the 145 regression cases is kept as a separate view and is never called independent.
3. **Scoring changes** [I]:
   - SQL: structured scoring (operation + value + entity/id set + unit + leak). Every reference SQL reproduces its label from the DB.
   - Documents: strict value/word/unit matching, with negative tests (`test_strict_matching.py`, `test_sql_scoring.py`).
   - The legacy substring scores are still reported.
   - Limitation [M, tested]: a neighbouring number's unit can satisfy the 30-character unit window.
4. **SQL fixes and accuracy** [M]:
   - Fixes: "most/fewest <records>" now counts records instead of summing a measure; "headcount" is a count; duplicate filters are removed. Built on dev fixtures where the count and amount leaders differ.
   - Original parser under structured scoring: dev 20/21, test 10/11, confirm 3/3. Its two failures had passed the substring check by accident: D015 and T030.
   - Hardened parser: **dev 21/21, test 11/11, confirm 3/3, 0 leaks** (one corrected held-out SQL pass).
   - T030's test result is not independent evidence, because the defect was first seen on that case.
5. **Unanswerable audit** [M]: all 20 cases were checked by full-text search over every document (any classification, any lifecycle) and every business table.
   - 1 answerable: D003, corrected.
   - 2 false premise (R014 Dubai office, R070 L1 card limit): the refusal stands; P7 should also accept a cited correction.
   - 10 related but not stated; 7 absent.
6. **Regression diagnosis** [M]: stage tracing over the 145 historical cases (120 ranked, 144 refs).
   - Outcomes: 129 found, **12 pool truncation** (authorized rank 6–16, cut by the 5-item reranker pool), **3 never retrieved**.
   - 0 losses in fusion, authorization, version filtering or the reranker.
   - Crowding: in 70/120 cases one document holds 3 or more of the top-5 slots.
   - Never retrieved: DOC-168 (P3-036/R037; adjudicated: DOC-170 is the correct in-force version) and the headcount hop DOC-038 (P3-056/062: a decomposition gap).
   - Dev split: 87 found, 11 pool truncation, 3 never retrieved.
   - **Adjudication** [M, post-hoc] of all 26 rank-loss cases under a rule fixed before scoring: 18 equivalent, 3 partially sufficient (lower authority, not credited), 1 irrelevant, 4 missing required evidence (multi-hop), 0 misleading, 0 wrong version.
   - **DOC-152 / G5-C011** [I, M]: a real defect. "Chat history" matched the compare pattern, which keeps superseded versions. Fixed with a regression test. Held-out run 3: 0 version errors.
7. **Candidate vs final recall** [M], historical, before reranking (authorized pool):

   | Stage | @5 | @10 | @15 |
   |---|---|---|---|
   | Candidate recall (authorized) | 0.896 | 0.972 | 0.972 |
   | Dense | 0.84 | — | — |
   | BM25 | 0.833 | — | — |

   - All refs in the top 5: 105/120 cases; in the top 10: 116/120.
   - Final R@5 is 0.917 (historical labels) and 0.958 (adjudicated).
8. **Experiments run** [M] (one variable each, paired bootstrap; decisions on adjudicated labels):
   - **A, pool 10** (exp_026/027):
     - historical: R@5 +0.017 [−0.025, +0.058], not significant;
     - adjudicated: R@5 −0.004 [−0.037, +0.029], multi-hop 5/11 unchanged;
     - reranker time about doubles.
     - **Rejected.**
   - **E1, pool 10 for multi_hop/compare only**: no change, multi-hop 4/11. **Rejected.**
   - **E2, bounded decomposition for multi_hop/compare** (≤ 3 retrievals, no loop):
     - adjudicated: multi-hop **5/11 → 7/11**, R@5 +0.008 (2 wins, 0 losses), MRR −0.001 (not significant);
     - dev: multi-hop 8/17 → 10/17, R@5 +0.013, MRR −0.006 (not significant);
     - historical: multi-hop 3/11 → 5/11;
     - balanced serving p95 **5.40 s vs 2.20 s**.
     - **Not selected** under the 2 s budget, the same rule that rejected adaptive. It ships off (`adaptive.decompose_intents`) for P7/P9.
9. **Experiments skipped** [M-justified]:
   - pool 15: candidate recall @15 = @10.
   - B (RRF): 0 fusion losses.
   - C (BGE-M3) and D (fixed_256): only 3 never-retrieved refs, which are a label limitation and a decomposition gap, not embedding or chunking failures.
10. **P3 vs original P5 vs hardened P5** [M] (evidence-level, retrieval-only; R@1 / R@5 / MRR, multi-hop all-hops@5):

    | Set | P3 (exp_017, 63 items) | Original P5 | Hardened P5 (production unchanged) |
    |---|---|---|---|
    | 145 historical labels | 0.750 / 0.958 / 0.893, 7/11 | 0.625 / 0.917 / 0.809, 3/11 | 0.625 / 0.917 / 0.809, 3/11 (exp_026) |
    | 145 revalidated labels | — | 0.626 / 0.919 / 0.809 | not re-run |
    | 145 **post-hoc adjudicated** | — | not measured | **0.758 / 0.958 / 0.902, 5/11** (exp_027) |
    | P5 dev 120 | — | 0.601 / 0.880 / 0.798, 7/16 (v1.1) | 0.594 / 0.881 / 0.792, 8/17 (errata view; D003 now has evidence) |
    | Held-out test + confirm | — | 0.763 / 0.956 / 0.905, 11/12 | 0.763 / 0.956 / 0.907, 11/12, 0 version errors (exp_030) |

11. **Historical vs revalidated or adjudicated** [M]:
    - Historical-label comparability: R@5 is still −0.042 vs P3; not recovered.
    - On adjudicated current-corpus labels the system reaches the aspirational R@1 0.75 / R@5 0.958 / MRR 0.89 targets. [Inf] The historical regression is therefore mostly label coverage, not retrieval quality.
    - This recovery comes from crediting equivalent evidence **post hoc**, not from a system change, and is not independent evidence.
12. **Multi-hop** [M]: adjudicated 5/11 in production; 7/11 is reachable only with decomposition (off for latency). The 7/11 objective is **not met in production**. Held-out: 11/12.
13. **Latency and RAM** [M]:
    - Balanced serving benchmark, 290 queries per configuration: production p50/p95 **1.45 / 2.20 s**; 89 % of questions within 2 s. p95 is **> 2 s** (P9, unchanged).
    - Retrieval-run peak process RSS: 1.33–1.44 GB.
    - In-run experiment latency is unreliable under load and is not used for decisions.
14. **Republication** [M, I]:
    - The 16 PDFs keep the same sha256. Cause: `OCR_LOGIC_VERSION` ocr-2.1 → 2.2 (the UTF-8 fix) is part of the idempotence key. Re-processing was intended; there are no duplicate chunks.
    - A real defect was found and fixed: same bytes with changed **governed metadata** (ACL, classification, supersedes, …) were skipped as "unchanged". DOC-168 had a stale `supersedes`.
    - Now re-processed with fresh approvals and an audit event; integration test added.
    - The production re-ingest (backup first) re-published only DOC-168.
15. **External references** [M]:
    - 20 documents, all in `external_sources.yaml` with URL, publisher, licence and hash; all U.S. federal public domain. By phase: P1 4, P2 2, P3 6, P5 8. 0 synthetic stand-ins.
    - The recorded hash was re-verified from retained raw bytes for **5/20**. For the other 15 [U], only the reviewed text copy was kept.
    - The registry header said "six"; it is now corrected.
16. **Production index** [M]: `chunks_8b119cdc8c7f`.
    - 178 published documents; catalog chunks = FTS rows = Qdrant points = manifest = **2,009**; 0 duplicate chunk ids.
    - Every point's payload (ACL, classification, version fields) matches the catalog: 0 mismatches.
    - 0 published chunks lack a citation locator. Audit chain OK.
    - The final configuration (the production baseline) was evaluated on this index: exp_026–030.
17. **Held-out history** [M]:
    - Retrieval: run 1 (cap 2, provisional), run 2 (shipped baseline), **run 3** (exp_030, after the hardening freeze, the one permitted corrected pass).
    - SQL: run 1 (original scoring), run 2 (structured scoring + hardened parser).
    - No setting was chosen from held-out results.
    - The T030 and C011 defects were first observed on held-out cases, so their post-fix held-out results are not independent.
    - A supplementary unseen set is **planned, not built** (EVALUATION.md). It needs about 10–15 new internal documents, because only about 5 internal evidence families are unused.
18. **Tests and coverage** [M]: `tasks.py check` passes: ruff clean, mypy --strict clean (118 files), **377 passed** (was 328). Coverage is **84 %** (was 85 %; the new experiment and diagnosis code is exercised mostly by scripts, not unit tests). Frontend vitest: 14 passed.
    - New tests: `test_sql_scoring.py`, `test_strict_matching.py`, `test_intent_rerank_pool.py`, a history-noun parametrized test, and a metadata-change ingestion test.
    - The 40-case judge-calibration pack is unchanged.
19. **Shortfalls**:
    - Historical-label regression is not recovered (R@5 0.917).
    - Multi-hop 7/11 is not met in production.
    - Serving p95 is 2.20 s (> 2 s).
    - 15/20 external hashes cannot be re-verified offline.
    - Answer-level semantic scoring and false-premise handling are P7 items.
    - Labels remain assistant-written (not human-approved).
20. **Budget**: hardening ≈ 1.9 h. Phase 5 total ≈ 4.3 h vs the 3 h target (+1.3 h, user-requested hardening). Project ≈ 5.1 h of 20 h used, **≈ 14.9 h left**.


## Corrective pass: live-application routing (2026-12-17; commit times 15:14-15:53 IST, ≈ 0.65 h wall clock; earlier "16:05 / 0.85 h" was an estimate, corrected)
**Why:** a live API check found (a) mixed data + document questions silently dropped the
document half, (b) a policy-rate question answered with unrelated expense claims, (c) headcount
never reached SQL. The SQL evaluation had called the parser directly, so **every SQL score above
(dev 21/21, test 11/11, confirm 3/3) is PARSER-LEVEL**; end-to-end held-out SQL correctness is
unmeasured until Phase 7 (no held-out run in this pass).
**Implemented [I]:**
- `sql/routing.py`: clause-level document / SQL / mixed classification (rule vocabulary beats
  table words; record markers; document references). The 11-intent router is unchanged.
- Mixed orchestration (`answer_service`): SQL runs on the record clause only; retrieval and
  verification run on the document clause(s), carrying entities across; each component is
  answered or explicitly named. A denied data part says only "not available with your access".
- No cross-path recovery: a denied SQL question is never re-asked through documents, and a
  document clause never reaches SQL.
- SQL refuses to answer a different question: unapplied named entities and periods, value vs
  listing, and "in INR" as a unit. These guards exposed and fixed two older wrong answers:
  - G5-R002 counted all leave records instead of one person's leave;
  - G5-R032 returned "No records match" for London payroll in INR (now 19,29,584.50).
- An outage in a mixed answer reads "not answered right now", not "no evidence".
- Citation version [M]: DOC-129 is an unversioned dataset view, so an empty version is correct;
  versioned documents carry theirs. Nothing invented.

**Measured [M]:** see EVALUATION.md "Application-level results".
- Live API, 10 checks (corrected breakdown): deterministic SQL answers correct 4/4 (L04 3,
  L05 80, L10 19,29,584.50, plus the SQL half of L01/L02); SQL denial correct 1/1 (L06, no
  figures); partially answered 3 (L01, L02: SQL part correct, document part unavailable; L07:
  denied-part note correct); **0 model-generated answers** in this run: L03, L08, L09 and the
  document parts of L01/L02 were refused by RAM admission (not bypassed). The first live
  check, before this pass, verified 3/3 real-model document answers.
- **Closing pass 2026-12-17 (Phase 6 closure, RAM available):** 19 dev questions through the
  authenticated live API with the real local model, see phase-06-report.md § Closing pass and
  `docs/experiments/p6_closing/`. Mixed-answer "complete" means both parts are present or
  explicitly limited (structural); semantic correctness is a Phase 7 measurement.
- Tests: `test_routing_orchestration.py` (66 cases through `AnswerService` and the API:
  - the 3 defects and their variations;
  - policy questions that use table words;
  - count, sum, average and ranking;
  - unsupported cases;
  - partial mixed answers;
  - cross-path authorization;
  - citation owner-scoping and version metadata).

**Not measured [U]:** real-model mixed answer correctness (RAM), end-to-end held-out SQL (P7).
**Consequence of the no-recovery rule:** G5-R072-style questions (an employee whose SQL scope
denies company-wide asset counts) no longer get the figure from the employee-wide refresh document.
This is accepted as the safer behaviour; revisit in P7 with an explicit policy for
"document readable, data scope denied".

## Phase 5 gate self-assessment (conditional autonomous run, user-authorised; NOT external review)
- **End user:** routing, aggregations, mixed completeness, abstention, partial-answer wording and
  citation access are verified through the API. Answer text quality depends on the generator
  (P7).
- **Business analyst:** counts, sums, averages, rankings, filters, units and periods are checked
  against reference SQL (20/20). Known wrong operations are now refused instead of answered.
  The aggregate-vs-listing coverage of the template parser stays narrow (P7).
- **Evaluation:**
  - Parser-level and end-to-end results are reported separately.
  - Routes were frozen before the fix (lock hash); the 2 cases that lost independence are
    disclosed.
  - No held-out run; original artifacts preserved; unmeasured items labelled.
- **Security:**
  - Deny by default; 0 leaks; no cross-path recovery in either direction (tested).
  - Denials disclose no values or counts.
  - Citations are owner-scoped (404 for others).
  - Hosted providers are still disabled.
- **Engineering:**
  - Production config unchanged except routing.
  - Affected suites pass; the full `tasks.py check` runs before the commit.
- **Status: APPROVED WITH DEFERRALS.**
  - Deferrals:
    - multi-hop generation quality, semantic answer scoring, end-to-end held-out SQL and the
      supplementary set (P7);
    - serving p95 2.20 s (P9);
    - external hash limits (accepted);
    - real-model mixed correctness (blocked by RAM; retried in P6/P7).
  - Under the user's conditional authorisation, Phase 6 begins.
