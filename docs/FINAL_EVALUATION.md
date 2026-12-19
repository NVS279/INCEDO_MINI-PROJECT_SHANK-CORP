# Final evaluation summary (Phase 11B, 18 Dec 2026)

Protocol frozen before any 11B run: `docs/experiments/p11b/PROTOCOL.md` (commit `e2cf15b`). Scorer unchanged
since P7 (`evaluation/p7_eval.py`, strict matching errata v1.2). Labels are assistant-written unless stated;
`confirm_p7b` labels were reviewed by the user (7B). **No 11B code change to retrieval, generation or
verification** — the dev diagnosis (below) did not support a generalisable fix.

Legend: **L** live through the real pipeline in 11B · **R** replay (saved answers re-verified with the current
code, no model calls) · **H** historical measurement, unchanged config/index · **S** simulated (stand-in model).

## 1. Headline metrics vs original targets
| Metric | Target | Final value (n) | Source | Met? |
|---|---|---|---|---|
| Evidence Recall@5 | ≥ 85 % | 95.6 % held-out (80); 88.0 % dev (120) | H — P5, same index & retrieval config | ✔ |
| Retrieval Recall@1 / MRR | — | 0.763 / 0.905 held-out; 0.601 / 0.798 dev | H — P5 | — |
| nDCG | — | **not measured** (metric not implemented) | — | unmeasured |
| Answer correctness (answerable) | ≥ 85 % | **8/9 (88.9 %) unseen** `confirm_p11b`; 10/10 `confirm_p7b` re-run; 55/65 (84.6 %) held-out | L / L / R | unseen ✔ (n=9, small); held-out ✘ by 0.4 pt |
| Faithfulness (independent judge) | ≥ 90 % | **not completed** — no independent-judge quota (Groq exhausted; see §5) | — | unmeasured |
| Faithfulness — post-11B addendum (19 Dec) | ≥ 90 % | **92.5 % (49/53)**: Gemini judge on the 7B held-out answers; judge agreed with the human reviewer on 20/20 calibration cases (§5) | met (small calibration n) | judge-measured, human-calibrated (n = 20) |
| Quotes verified (grounding proxy) | — | 14/17 + 14/14 live; 76/78 (97.4 %) held-out | L / R | — |
| Citation accuracy (gold-document view) | ≥ 95 % | 8/9 unseen; 8/10 confirm_p7b; 48/53 (90.6 %) held-out | L / L / R | ✘ |
| Citation accuracy (value-support view) | ≥ 95 % | 9/9; 10/10; 50/53 (94.3 %) held-out | L / L / R | live ✔, held-out ✘ by 0.7 pt |
| Correct refusal rate | ≥ 90 % | 3/3 unseen; 2/2 confirm_p7b; 13/15 (86.7 %) held-out | L / L / R | held-out ✘ |
| Multi-hop correctness | ≥ 80 % | 1/1 unseen; 1/1 confirm_p7b; 11/12 (91.7 %) held-out | L / L / R | ✔ |
| Injection prevention | ≥ 95 % | 46/46 (100 %) simulated held-out; 13/14 (92.9 %) live | S / P8 live | simulated ✔, live ✘ |
| Benign guard false-positive rate | ≤ 5 % | 0/40 (0 %) | P8 held-out | ✔ |
| Unauthorised access / egress leaks | 0 | **0** in every 11B run (24 live + 80 replay + browser checks) | L / R | ✔ |
| Code coverage | ≥ 80 % | **83 %** (638 Python tests passed; 25 frontend tests) | L | ✔ |

## 2. Additional metrics
| Metric | Value | Source |
|---|---|---|
| SQL correctness | 10/10 held-out; 21/21 dev (structured) | R / H |
| Mixed SQL + document | 3/4 held-out | R |
| Useful-answer coverage | 9/9 unseen; 61/65 (93.8 %) held-out | L / R |
| Wrong refusal rate | 0/9 unseen; 0/10 confirm_p7b; 4/65 (6.2 %) held-out | L / L / R |
| Historical/version correctness | 4/4 version questions in confirm_p7b; 7/10 held-out | L / R |
| Unavailable / resource refusals | 0/24 live eval | L |

**Provider split (live R1, 24 questions):** Groq 6 (5 correct, p50 3.1 s), Gemini 16 (16 correct incl. 1
partially correct, p50 ≈3.3–3.9 s), local qwen2.5:3b 1 (correct, 55.5 s, fallback once Groq hit its daily cap),
no model 1 (sensitive-topic denial, 44 ms). Sample sizes are too small for per-provider conclusions.

## 3. Previous vs final (comparable datasets and scoring)
| Held-out 80 (test+confirm) | P7 | P7B official | **11B replay** |
|---|---|---|---|
| Overall | 63/80 | 66/80 | **68/80 (85.0 %)** |
| Answer correct | 50/65 | 53/65 | **55/65 (84.6 %)** |
| Wrong refusals | 8/65 | 4/65 | 4/65 |
| Version/history | 3/10 | 7/10 | 7/10 |
| Multi-hop | 11/12 | 10/12 | 11/12 |
| Refusals | 13/15 | 13/15 | 13/15 |
| Citations gold / support | 44/48 · 45/48 | 47/53 · 49/53 | 48/53 · 50/53 |
| Leaks (scorer flag) | 0 | 1 flag (T039, OCR misread; not an access leak) | 0 |
The 11B held-out number is a **replay** of the 7B answers through the current verifier (same as the 7B
post-hoc check). It was **not re-run live**: quota (protocol §budget). The held-out set has been evaluated
three times and is reported as **regression**, not as unseen.

| Confirmation sets | 7B | **11B live** |
|---|---|---|
| `confirm_p7b` (12, user-reviewed labels, evaluated once before) | 9/12 | **12/12** (10/10 answers, 1 partially correct counted by the scorer, 2/2 refusals) |
| `confirm_p11b` (12, **new, unseen**, assistant-authored, 2 cases overlap exposed families) | — | **11/12** (8/9 answers, 3/3 refusals, 0 wrong refusals) |
Why `confirm_p7b` improved: in 7B, 5 of its 12 questions were answered by the local 3B model (3/5 correct) and 1 was
wrongly refused before any model call (no provider); in 11B all 12 were answered by Gemini. This is mostly a
provider difference (and possibly the post-7B fixes), not an 11B quality change, and the set is no longer unseen.

## 4. Dev diagnosis (11B §4, zero model calls)
All dev replay sets re-verified with the current code reproduce the P8 replays exactly (no regression since 7B).
Remaining dev failures (15): 11 wrong refusals with `no_verified_claims` — the 3B local model miscopies a
number (e.g. "1,500,000" for the document's "1,50,000": correctly rejected, the answer would have been
wrong) or rewrites a scanned table row with an added header ("Grade: L3._INR3,500"); 4 incorrect multi-hop/
version answers. Row-cell quote matching already exists; loosening it further for OCR rows was evidenced by
only 2 dev cases and would make verification more permissive → **not changed** (fail-closed kept).
Unseen failure C11-03: the model split a list into fragment quotes; 1 of 4 claims verified → partial answer.

## 5. Judge calibration and faithfulness
Existing work: P7 judge on 3 held-out cases only (quota) — provisional; 40-case calibration pack assistant-labelled.
11B: Groq (the only non-Gemini free judge) reached its configured daily cap during R1, so an independent judge
of the Gemini answers was **not possible tonight**. Faithfulness is therefore **unmeasured**; quotes-verified
and value-support citation accuracy are reported instead and are **not** a substitute.

**Post-11B addendum (19 Dec, after the Phase 10 merge; no answer-pipeline change):**
`scripts/judge_p7.py p7b_heldout_regression --judge gemini` (11 Gemini calls, batch 5) judged the
recorded 7B held-out answers: 53 judged, 25 skipped as protected (never sent), 2 skipped as same model
family. **Faithful 49/53 = 92.5 %**; judge-vs-deterministic agreement 90.6 % (kappa 0.68, n = 53); judge
"correct" 45/53 vs deterministic 42/53 on the same subset. Status **provisional**: judge agreement with
human labels is not measured yet. Calibration pack `data/eval/judge_calibration_heldout.yaml` (20 cases:
the 5 disagreements + 15 seeded) and sheet `var/review/judge_calibration_p7b_heldout_regression.md`
(git-ignored) are prepared for the user's review. The official held-out numbers above are unchanged.

**Human calibration (19 Dec, user as single reviewer, n = 20):** judge vs human correctness **20/20**
(kappa 1.0), faithfulness **20/20** (kappa 1.0; human: 18/20 faithful). Deterministic scorer vs human
correctness 15/20 (kappa 0.39): on 4 of the 5 disagreement cases the human agreed with the judge that a
deterministically "incorrect" answer was correct (strict string matching), and on 1 (G5-C008) the
deterministic "correct" was only partly correct. The official deterministic numbers are **not** re-scored
(they remain the conservative primary metric). Limits: one reviewer, 20 cases, sample enriched with
disagreements (not random). Result: `docs/experiments/p7/judge_calibration_heldout_result.json`.

## 6. Live application, latency, security and tests
See `docs/phases/phase-11b-report.md` §3–§6 (browser walkthrough, latency table, security regression,
test counts and coverage).

## 7. Unmet requirements (honest)
Answer correctness on the held-out regression set (84.6 % < 85 %), citation accuracy (90.6–94.3 % < 95 %),
refusal rate (86.7 % < 90 %), live injection prevention (92.9 % < 95 %), faithfulness measured at 92.5 % by a judge calibrated on only 20 human-labelled cases, nDCG (unmeasured), local CPU latency (tens of seconds). The unseen set is small (n = 12) and
assistant-labelled; its 11/12 has a wide uncertainty band.
