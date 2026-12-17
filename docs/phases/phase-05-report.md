# Phase 5 report — secure NL→SQL, table citations, 180-item corpus, frozen 200-case evaluation
Status: **gate reached 2026-12-17; awaiting user approval.** Plan `docs/phase_plans/05.md` (+ the two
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
  - In 22 of 23 rank losses, a new Phase 5 document ranks above the labelled evidence. In the cases inspected, it states the same fact.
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
- **Caveat:** G5-T030 ranked offices by amount instead of count, and passed only because HYD leads both (backlog).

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
- 16 unchanged documents were re-published at the full P5 ingest with the same sha256 (cause not yet found; P6).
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
