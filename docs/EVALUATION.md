# Evaluation — definitions, data splits and current results

## Data splits
| Split | File | Size | Labelled by | Use |
|---|---|---|---|---|
| Phase 1 dev seed | `data/eval/seed_questions_p1.yaml` | 44 cases (31 with gold chunks) | assistant (Claude Code), from `data/facts.yaml`; **not human-reviewed** | development only: tuning is allowed, so scores are optimistic |
| Phase 2–3 dev additions | `dev_p2.yaml`, `dev_p3.yaml`, `dev_p3_multihop.yaml` | 101 cases | assistant | dev; with the seed = the **145 exposed cases** (regression suite, original labels kept) |
| Revalidated regression view | `regression_145_revalidated.yaml` (generated) | 145 | assistant; changes in `revalidation_p5.yaml` (3) | current-corpus truth, scored beside the historical labels |
| **P5 primary set (FROZEN)** | `golden_p5.yaml` + `golden_p5.lock.json` | 200: dev 120 (87 reused + 33 new), test 60, confirm 20 | assistant-validated (chunk text + DB), **not human-approved** | dev = tuning; test = held-out, reported only; confirm = touched once per gate. Families never span splits |
| Judge calibration | `judge_calibration_p7.yaml` | 40 dev cases | pending **user** review (P7) | calibrate LLM judges; never held-out cases |

P5 primary categories: single_doc, multi_hop, sql, version_conflict, unanswerable, acl, conversational,
mixed (SQL + documents). SQL cases are scored by `scripts/eval_sql.py` (status + values, leak check).
Phase 1–3 categories: table, single_doc, version (incl. as-of and compare), dataset (XLSX/CSV), external,
ocr, acl (must-not-retrieve / must-not-say canaries), unanswerable. Each case has a persona (an
employee ID), so access control is evaluated with real identities. Gold references are text spans
(`contains`) that `evaluation/golden.py` resolves to chunk IDs in the live catalog at run time;
a gold span that no longer exists fails validation instead of silently scoring zero.

## Metric definitions (`evaluation/metrics.py`, `evaluation/runner.py`)
- **hit@k**: at least one gold chunk among the top-k retrieved chunks. **recall@k**: share of gold
  chunks in the top-k. **MRR**: mean of 1/rank of the first gold chunk (0 if absent).
- **Leak**: a forbidden document retrieved (`must_not_retrieve`) or a forbidden string in the
  answer (`must_not`). Target: **0**, a hard gate.
- **Correctness** (answer cases): status `answered`/`partial` **and** every expected string appears
  in the answer after lower-casing, whitespace folding and removing digit-group commas
  ("3,500" = "3500"). A correct paraphrase that words the key fact differently ("four thousand"
  vs "4,000") counts as wrong — a documented limitation; judge/NLI scoring arrives in Phase 7.
- **Useful-answer coverage**: share of answer cases that were answered or partially answered.
- **Correct refusal** (refuse cases): status `refused` with no leak.
- **Quote verification rate**: verified citations ÷ citations proposed by the model.
- **Unavailable**: model/RAM/egress failures. Counted separately, never as a correct refusal.
- **Latency**: wall time per case (p50/p95), retrieval and LLM components. **RAM**: minimum system
  available and peak Ollama process-tree RSS, sampled every 0.25 s.

## Results
See `docs/EXPERIMENTS.md` (leaderboard) and `docs/experiments/exp_001.md` (details).
Phase 5 (retrieval-only + deterministic SQL; answer-level metrics are Phase 7 items):
| Set | R@1 | R@5 | MRR | Notes |
|---|---|---|---|---|
| 145 historical labels, P3 reference (63 items, exp_017) | 0.750 | 0.958 | 0.893 | comparability anchor |
| 145 historical labels, 180 items (exp_020) | 0.625 | 0.917 | 0.809 | regression, see ADR 0020 |
| 145 revalidated labels (exp_021) | 0.626 | 0.919 | 0.809 | current-corpus truth |
| P5 dev 120 (exp_024 baseline) | 0.601 | 0.880 | 0.798 | multi_hop all-hops 7/16 |
| P5 held-out test 60 + confirm 20 (exp_023 run 2) | 0.763 | 0.956 | 0.905 | test R@5 0.976, confirm 0.900; 0 leaks |
SQL accuracy: dev 21/21, test 11/11, confirm 3/3, 0 leaks (`var/eval/sql_*.json`).


## Phase 5 hardening (2026-12-17): corrected scoring, errata v1.2, post-hoc adjudication
**Label sets, kept apart in every report**
| Set | File | What it is |
|---|---|---|
| Original (frozen) | `golden_p5.yaml` + lock | v1.1 labels, never edited |
| Corrected | `golden_p5_v1_2.yaml` (generated) | + errata v1.2 (`golden_p5_errata_v1_2.yaml`): source-grounded corrections (G5-D003 answerable) and units for weak numeric labels; written without looking at system output |
| Historical 145 | the 4 P1-P3 files | original Phase 1-3 labels (comparability) |
| Revalidated 145 | `regression_145_revalidated.yaml` | 3 independent label changes (`revalidation_p5.yaml`) |
| **Post-hoc adjudicated 145** | `regression_145_adjudicated.yaml` | original labels + equivalent evidence found by INSPECTING SYSTEM OUTPUT (`adjudication_p5_posthoc.yaml`); never reported as independent |

**SQL scoring (structured, `sql_expectations_p5.yaml`)**: a case passes only if the parser's
operation matches (dataset, aggregation, measure, grouping, filters, ranking, limit) AND the result
value is within tolerance / the ranked entity and id set match / the unit is shown, with no leak.
Reference SQL for every answered case reproduces its label from the DB (`--audit` in the build).
The old substring rule is still reported as `legacy_accuracy`.

**Document answers (`metrics.strict_match`)**: numbers are compared by value as whole tokens
("3" never matches "30", "13", "2023", "3,500"; "five" matches "5"); percent labels need "%";
listed units must appear within 30 characters; text labels match on word boundaries. Known
limitation: the unit window can be satisfied by a neighbouring number's unit (tested and
documented); full semantic scoring of document answers is Phase 7. `correct_legacy` keeps the
substring rule for comparability with Phases 1-4.

**Unanswerable audit (all 20 unanswerable cases)**: full-text search of every published and
quarantined document (all classifications, independent of persona and retrieval) plus the
business tables. Result: 1 answerable (G5-D003, corrected), 2 false-premise questions answerable
by correction (refusal label kept, noted for P7), 10 related-but-not-stated, 7 absent.

**Stage diagnosis** (`scripts/diagnose_retrieval.py`, `evaluation/stage_diagnosis.py`): traces
dense / BM25 / fused / authorized / reranker pool / final ids for every retrieval call and
classifies each missed gold reference by the first stage that lost it. Candidate recall@k is
measured before reranking (the ceiling for a pool of size k).

## Supplementary confirmation set (PLANNED, not built - Phase 7)
The P5 test and confirmation splits have been run (test/confirm retrieval twice, SQL twice incl.
the corrected-scoring pass), so they are reported evidence, no longer untouched validation.
Plan for a genuinely unseen supplementary set before the final gate:
- 40 cases, built in Phase 7 BEFORE any Phase 7 tuning run, frozen with its own lock file.
- Families: only evidence families in NO existing split, checked by `split_integrity` against
  all P5 splits. Measured 2026-12-17: at most 14 families have no case in any split, and 9 of them
  are single external references (DOC-006/039/040/069/119/144/145/146/148); only ~5 internal
  families remain (oncall/DOC-066, DOC-064, DOC-118, DOC-138, possibly DOC-030). A 40-case set
  with full family separation therefore needs ~10-15 NEW internal documents (each its own
  family, same generator, distinctness check) in Phase 7 - budget ~1 h.
- Category mix mirrors the primary set (single 10, multi-hop 6, SQL 5, version 6 - spread over
  at least 4 policies, fixing the single-policy version limitation - unanswerable 4, ACL 4,
  conversational 3, mixed 2).
- Labels: structured SQL expectations + strict-match units from the start; unanswerable cases
  audited by full-text search before freezing.
- Used once, after the Phase 7 configuration is frozen; never for selection.

## Route semantics (P5 corrective pass, defined 2026-12-17 BEFORE the routing fix)
Classification of a retrieval-intent question (the 11-intent router runs first and is unchanged;
greetings, out-of-scope etc. never reach this step):
| Route | When | Execution | Outcomes |
|---|---|---|---|
| `document` | every clause asks for a rule, rate, entitlement, allowance, eligibility, limit, threshold, approver, procedure or deadline, or names no business dataset | authorized hybrid retrieval → generation → verification | verified answer, or **evidence-based abstention** after authorized retrieval (an unanswerable question still retrieves first) |
| `sql` | every clause asks for an aggregate or listing over business RECORDS (counts, headcount, totals, averages, rankings, "my ..." records, status/period-bounded actuals) | authorized SQL sandbox only | computed answer with `[D1]`; `empty`; **denied** = refusal with no values, counts or document fallback; `unsupported` (no template, nothing denied) → treated as `document` |
| `mixed` | at least one record clause AND at least one rule/document clause | each component independently: SQL on the record clause, retrieval + verification on the document clause(s) (shared entities carried over, e.g. the office) | both verified parts shown, each with its own citations; a component that cannot be answered is NAMED as missing ("not answered: ...") - never silently dropped; a denied SQL component discloses nothing beyond "not available with your access" and is never recovered from documents (and documents denied by ACL are never recovered from SQL) |
A clause is a record clause only if it names a business dataset AND asks an aggregation/listing
over records; rule vocabulary (rate, allowance, entitlement, eligible, limit, threshold, policy,
approves, must, within, deadline, "do ... get", "can ... claim") makes it a document clause even
when it mentions an expense, claim or leave term.
**Levels of evidence reported separately**: routing accuracy (classifier vs frozen expected
routes, `routing_variations_p5.yaml` + dev SQL/mixed cases), SQL parser accuracy
(`scripts/eval_sql.py`, parser only), end-to-end SQL correctness (through `AnswerService`, the
live API path, no LLM needed), mixed-question component completeness, citation validity,
authorization outcomes, and real-model answer correctness where measured.
**Relabelled**: every SQL score reported before this pass (dev 21/21, test 11/11, confirm 3/3)
is PARSER-LEVEL. End-to-end held-out SQL correctness is unmeasured until Phase 7.

**Amendments after the freeze (disclosed):** (1) a clause that names a document as its source
("... in the Q2 pipeline report", "according to ...") is a document clause - found on dev case
G5-R018; (2) the SQL service refuses (as `unsupported`, never `denied`) a query that would answer
a broader or different question: a named entity or period it cannot apply ("Om Bose", "Dubai",
"H1" on a table without quarters), a value asked but only a row listing computable ("What was
Silver attainment?"), and "in INR" is a unit, not a currency filter. Found on dev cases and
fixtures. **Independence**: RV-I08 and RV-I12 exposed the dataset-name false positive of the
entity guard ("IT tickets", "SLA") and influenced that fix -> no longer independent; the other
13 independent variations were never used for a fix. Fiscal-year tokens are not checked by the
guard (single-fiscal-year snapshot; limitation).

### Application-level results (P5 corrective pass, 2026-12-17; `scripts/eval_app.py`)
| Level | Set | Result |
|---|---|---|
| Routing accuracy (classifier, frozen routes) | 15 dev / 15 independent variations | 9/15, 9/15 before the fix -> **15/15, 15/15** after (2 independent cases lost independence) |
| Routing accuracy (through `AnswerService`) | 21 dev golden SQL + mixed | **21/21** |
| SQL parser accuracy (`eval_sql.py`, parser only) | dev 21 | 21/21 (unchanged) |
| **End-to-end SQL** (query the APP executed + answer shown) | dev golden | **20/20** answered cases + 2/2 denied without disclosure |
| SQL path executed when routed (or correctly denied) | variations | 8/8 dev, 10/10 independent |
| Mixed completeness (both parts present or explicitly named) | 6 dev mixed + 7 variations | 6/6, 3/3, 4/4 |
| Citation validity / leaks | all | 100 % valid, **0 leaks** |
| Real-model answer correctness | 6 dev mixed | **not measured**: every document part was refused by the RAM admission guard (4.97-5.6 GB free < 5.6 GB needed with other apps open); not bypassed |
Deterministic runs use `NoModelLLM` (0 model calls); document components there are "not
generated", never counted as correct.


## Phase 6 closing pass — live integration (2026-12-17, dev questions only; not a P7 evaluation)
Real authenticated API, real local generator. Evidence: `docs/experiments/p6_closing/`.
- Documents 4/4 correct values; SQL 6/6 (count, count, avg, sum, weighted sum, ranking);
  unanswerable 2/2 refused; denial 2/2; cross-path mixed correct (data part denied, authorized
  document part answered); real-model mixed 2/2 **structurally complete** (both parts present
  and cited). Local protected-data answers: 2 answered, 1 refused at verification.
- These are representative checks (n = 19), labelled [M] live. They are not a semantic
  correctness or faithfulness score; that is Phase 7 (judge calibration, full mixed/multi-hop).
- Parser-level SQL (dev 21/21, test 11/11, confirm 3/3) and end-to-end SQL (dev 20/20 via
  `scripts/eval_app.py`) remain separate numbers; held-out end-to-end SQL is unmeasured (P7).

## Phase 7 assessment criteria (fixed 2026-12-17, BEFORE the frozen runs and any judging)
Harness: `scripts/eval_p7.py` → `evaluation/p7_eval.py` runs every case through the real
`AnswerService.ask` (identity, authorization, routing, retrieval, version filter, generation,
verification, SQL, mixed orchestration, citations). Labels are never edited to fit outputs.

| Metric | Definition (deterministic unless stated) |
|---|---|
| Answer correctness | answer case: status answered/partial AND every expected value present (`strict_match`: whole values, unit **bound to that number** — P7 fix, ADR 0024) |
| Outcome classes | correct · partial_correct (correct values, some claims dropped) · incorrect · wrong_refusal · unavailable · correct_refusal · answered_should_refuse · leak |
| Overall correctness | over ALL attempted cases; unavailable and refusals count as not correct |
| Conditional correctness | correct / answered (reported separately, never instead of overall) |
| Coverage | answer cases with status answered/partial |
| Multi-hop correctness | answer correctness on `category: multi_hop` |
| Refusal correctness | refuse cases: status refused and no leak. False refusals = answer cases refused |
| SQL / mixed correctness | correctness on `sql` + `mixed` cases (expected values come from the frozen labels; SQL values are computed locally) |
| Citation accuracy (gold-doc view) | every cited document ∈ gold documents (strict; under-counts restated facts) |
| Citation accuracy (value-support view) | every citation is a verified quote, no superseded document used, and from a gold document or containing an expected value |
| Citation completeness | gold-doc view: every gold document cited; value-support view: every expected value supported by some cited quote |
| Faithfulness | deterministic floor = verified quotes / proposed citations + NLI label counts; semantic = judge `faithful` (provisional until human calibration) |
| Judge correctness | independent judge (different model family from the generator), structured verdict: correctness, faithful, missing, incorrect, reason |
| Latency | wall time per case (includes routing, retrieval, generation, verification), LLM time, simple vs complex split |

Judge eligibility: only cases whose cited documents AND gold labels are PUBLIC or INTERNAL
synthetic (and no SQL result) may go to a hosted judge, through the same egress gate; others are
"protected — deterministic + human review only". Judge verdicts stay **provisional** until
compared with the human-reviewed calibration labels (`data/eval/judge_calibration_p7.yaml`).
Reuse rule: an output is reused only for the same model, prompt, evidence (context chunk ids)
and dataset version; re-verification of saved outputs with a newer verifier is allowed and
labelled `__replay` (`scripts/replay_p7.py`).

## Phase 7 results (frozen held-out, `docs/experiments/p7/heldout_p7.json`)
Hybrid production routing, 80 cases (test 60 + confirm 20), run once after the freeze.
Overall 63/80 (78.8 %); answer 50/65 (76.9 %, target 85 %); conditional 87.7 %; multi-hop 11/12;
refusal 13/15; SQL 10/10, mixed 2/4; citation accuracy 91.7 % gold-doc / 93.8 % value-support
(target 95 %); quotes verified 69/72; 0 leaks; 0 unavailable; wall p50 6.7 s / p95 42.5 s.
Hosted-served 28/40 vs local-served 25/29 are different case populations (not a model comparison;
the controlled comparison is the dev common subset). Judge: 3 cases (quota) — provisional;
judge–human agreement unmeasured until the 40-case pack is reviewed. Details and failure analysis:
`docs/experiments/p7/README.md` §5–6, `docs/phases/phase-07-report.md`.

## Phase 7A (offline corrections, 2026-12-18) — dev only, no hosted calls
New frozen datasets:
- `version_fixtures_p7a.yaml`: 15 dev cases (current, named, archived, past-year, change,
  unchanged, unauthorized and absent version), from policy families the exposed held-out
  version cases do not use.
- `confirm_p7b.yaml`: 12-case UNSEEN supplementary confirmation set from unused evidence
  families. Frozen; labels await the user's review; evaluated only in Phase 7B.

Results (local 3B; details in `docs/experiments/p7/README.md` §7):
- Fixtures: 8 → 12/15, with 0 wrong answers.
- Dev version cases: 9 → 11–12/15.
- No regression on replayed dev runs.

New evaluation tooling:
- `eval_p7.py --dataset/--retry-unavailable`.
- `judge_p7.py` resumes and accepts `--dataset`.
- `replay_p7.py --dataset`.
- The calibration sheet puts its priority subset first.

The held-out 80 stays as recorded: **exposed**. Any rerun is a post-correction regression.

## Phase 7C role check (2026-12-18, ADR 0026)
`scripts/role_check.py` over `data/eval/roles_p7c.yaml`: 31 cases × 8 personas (IT L1, Ops L3 team
lead, IT head L5, Ops head, CFO, CHRO, CEO, system admin).
- **Model-free mode (default):** a stand-in "model" always quotes the evidence line that best
  overlaps the question (the nearest-fact failure seen live). It tests the safety net (guard, ACL,
  SQL scope, verification), independent of model quality.
- **`--live`:** uses the configured model.
- **Committed summaries:** `docs/experiments/p7/roles_<label>.json` hold ids, statuses, reasons
  and cited document ids only.

| Label | Mode | Pass |
|---|---|---|
| before | model-free | 11/30 (0 access leaks) |
| after3 | model-free | 31/31 |

**Expectation corrections**, recorded in the file and made before the final run:
- R28: DOC-087 also states the 30-day rule.
- R29: the CFO holds a named payroll grant.
- R20: now a directory answer.
