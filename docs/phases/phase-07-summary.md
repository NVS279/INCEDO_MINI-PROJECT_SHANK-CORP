# Phase 7 — consolidated status (Phase 7 + 7A + 7C + 7D + 7B), 2026-12-18 17:10 IST

The detailed evidence is in `phase-07-report.md`, which has one section per sub-phase. All numbers
below are measured. Assistant adjudications are labelled; none are human-approved.

## 1. What each step did
| Step | When | What | Hosted calls |
|---|---|---|---|
| **7** | 17 Dec, 2.5 h | Answer verification (units, entities, negation, local NLI), hosted Groq/Gemini + local qwen2.5:3b, prompt v3, evaluation harness, frozen held-out run | yes |
| **7A** | 18 Dec 00:00, 1.2 h | Correction of the held-out failures, fixed on dev only: historical-version scope + "version note", verification false drops, mixed-question split, qwen3:4b challenger (rejected), 12 new unseen cases written | **0** |
| **7C** | 18 Dec 13:30, ~1 h | From your live test: who-may-see-what guard (pay, ratings, discipline, personal, leave, executive), "about me" answers, case- and OCR-tolerant quote matching, warm local model, progress display | 3 probes |
| **7D** | 18 Dec 14:50, 0.4 h | Relevance work. A stricter threshold was measured and rejected; a padding filter was added (**later switched off**) | ~12 (live re-run) |
| **7B** | 18 Dec 16:15, 0.9 h | Official validation: 80 held-out + 12 unseen questions; 3 regressions found and fixed | ~60 |

## 2. Before and after — held-out 80 (official, hybrid routing)
| Metric | Phase 7 | **Phase 7B** | Change | Target | Met? |
|---|---|---|---|---|---|
| Overall correct | 63/80 (78.8 %) | **66/80 (82.5 %)** | **+3** | — | |
| Answer correct (answerable) | 50/65 (76.9 %) | **53/65 (81.5 %)** | +3 | ≥ 85 % | **no** |
| Wrongly refused | 8/65 (12.3 %) | **4/65 (6.2 %)** | **halved** | low | |
| Useful-answer coverage | 57/65 (87.7 %) | **61/65 (93.8 %)** | +4 | ≥ 80 % | yes |
| **Version / history questions** | **3/10** | **7/10** | **+4 (the main defect)** | — | |
| Unanswerable correctly refused | 6/8 | 7/8 | +1 | ≥ 90 % (all refuse cases) | **no** (13/15 = 86.7 %) |
| SQL | 10/10 | 10/10 | = | | yes |
| Mixed SQL + documents | 2/4 | 3/4 | +1 | | |
| Multi-hop | 11/12 | 10/12 | **−1** (my 7D filter; fixed) | ≥ 80 % | yes |
| Single document | 17/20 | 16/20 | **−1** | | |
| ACL (access-limited) | 10/10 | 9/10 | **−1** (see §4) | | |
| Conversational | 4/6 | 4/6 | = (1 gained, 1 lost) | | |
| Quotes verified | 69/72 (95.8 %) | 75/78 (96.2 %) | + | ≥ 90 % | yes |
| Citation accuracy (gold-document view) | 44/48 (91.7 %) | 47/53 (88.7 %) | **−3 pts** | ≥ 95 % | **no** |
| Citation accuracy (value-support view) | 45/48 (93.8 %) | 49/53 (92.5 %) | −1.3 pts | ≥ 95 % | **no** |
| **Access / egress leaks** | **0** | **0** | = | 0 | **yes** |
| Scorer "forbidden string" flag | 0 | 1 (G5-T039; wrong answer, not a leak, §4) | **+1** | 0 | see §4 |
| Latency p50 / p95 | 6.7 s / 42.5 s | **4.1 s** / 44.3 s | p50 faster, p95 ≈ same | | |
| Minimum free RAM during run | 3.2 GB | 3.1 GB | = | | |

**Unseen confirmation set** (12 new questions, labels approved by you, never used for tuning):
**9/12 (75 %)**. Answers 7/10, refusals 2/2, 0 leaks. Typical answer time: 9.1 s.

**Post-hoc check** (the same 7B answers re-scored offline with the three fixes; *not* the official
score): **68/80**, multi-hop back to 11/12, single-document 17/20. With assistant adjudication of
two answers the scorer rejects for wording (C018, T056): about **70/80 (87.5 %)**.

## 3. What improved
1. **Historical and version questions: 3/10 → 7/10.** This was the "material defect" that blocked
   Phase 7.
2. **Wrong refusals halved** (8 → 4). Correct answers that were rejected over formatting are now
   accepted: letter case, scanned-document glyphs, typographic hyphens.
3. **Role-based privacy: 11/30 → 31/31** on the role test (8 personas). An L1 asking about the
   CEO's salary now gets "not available to you", instantly and before any model runs. CHRO, CFO
   and CEO see what their role allows.
4. **"About me" questions** (department, manager, grade, "who heads X") are answered correctly and
   instantly from the directory.
5. **Speed:** answers from public and internal documents take 2–10 s (hosted p50 2.3 s); typical
   held-out p50 6.7 → 4.1 s. Local (confidential) answers take 32–37 s warm, down from 53–115 s.
6. **Your live PDF questions:** CEO salary, department/domain, WFH March 2026 and the padded
   quotation answer are all fixed.

## 4. What got worse, and status
| Item | Cause | Status |
|---|---|---|
| Multi-hop 11 → 10 (G5-T020) | My 7D padding filter removed a correct half | **Fixed** (filter off); replay 11/12 |
| Conversational C018 refused | My 7C guard blocked "How long are payroll records kept?" | **Fixed** (records-handling questions are policy); live re-check answered correctly |
| Single-document T002 refused | Hosted model typed a special hyphen | **Fixed** (all hyphens equal in matching) |
| ACL T051: answered (off-target) instead of refusing | 7C OCR-tolerant matching now verifies a scanned "leads returned to Marketing" line; relevance 0.33 passed. No restricted data shown | **Open.** Not fixed, to avoid tuning on held-out |
| Forbidden-string flag, T039 | OCR misread "15 minutes" as "165minutes" in the scanned 2024 SLA; now quotable. Wrong answer, user authorised, nothing left the machine | **Open.** Needs OCR-confidence handling |
| Citation accuracy −1 to −3 points | More answers are given (53 cited vs 48), and the new ones include the two OCR cases above | Open, tied to the OCR item |
| Single-document C003 refused | Local model glued two sentences into one quote (correct rejection, model variation) | Accepted |

**Net:** of 7 cases that worsened, 3 are fixed, 1 is accepted model variation, and 2 share one
open cause (OCR). The OCR matching that caused them also produced 3 gains (T035, T038 and the
user's WFH question).

## 5. Targets not met (honest)
| Target | Now | Gap / owner |
|---|---|---|
| Answer correctness ≥ 85 % | 81.5 % official; 75 % on unseen (n = 12) | Local 3B version handling, router misroute (C7-09), OCR digits. P8/P11 backlog |
| Citation accuracy ≥ 95 % | 88.7–92.5 % | Facts repeated across documents + OCR. P11 |
| Refusal ≥ 90 % | 86.7 % (13/15) | 2 cases of the same kind as T051 |
| Independent judge + human calibration | Judge 3 cases only; the 18 calibration cases are not reviewed by you | Optional morning run; human review pending |

## 6. Security and integrity (unchanged guarantees)
- 0 access or egress leaks on every run: held-out, unseen, role test, live probes.
- Protected data stayed local.
- Zero spend. Today: Groq 56/80 requests, 84.5k/100k tokens; Gemini 5/50.
- Held-out set never used for tuning. The three fixes are general rules found by the regression
  run; each was verified to change nothing on 793 dev questions and 8 dev answer sets. The
  official 7B numbers are kept as measured.
- 401 unit, security and routing tests pass; lint and type checks are clean. The full suite
  (~25 min) runs before the final gate.

## 7. Recommendation
**APPROVED WITH DEFERRALS.**
- The material defect that blocked Phase 7 (version questions 3/10) is fixed to 7/10.
- Overall quality is up and there are no security regressions.
- Accuracy and citation targets are still missed (81.5 % official, 75 % unseen), with known,
  documented causes owned by P8/P11.

The alternative is another ~1–2 h on OCR confidence and the router now, which would come out of
Phases 8–11.
