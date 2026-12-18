# Phase 7 report — generation quality, prompts, verification, automated evaluation

**Approval:** the user's instruction "APPROVED WITH DEFERRALS. Begin Phase 7." (2026-12-17).
**Time:** 21:09 IST to about 23:35 IST, ≈2.4 h of the 4–5 h phase budget (from `date` and commit
times). Config frozen 22:16 (commit 9a4fff4). Held-out run 22:17–22:53.
Labels: [M] measured · [I] implemented · [U] unmeasured · [D] deferred.
Detail: `docs/experiments/p7/README.md` (all runs), ADR 0024 (verification), ADR 0025 (hosted order,
reasoning budgets, judge). All evaluation goes through the real `AnswerService.ask`.

## 1. Baseline (recorded before changes) [M]
- **Index and retrieval:** index `chunks_8b119cdc8c7f` (2,009 chunks), hybrid weighted BM25 +
  dense, bge-reranker-v2-m3 INT8 (pool 5).
- **Generation:** prompt `answer_v2`. Local generator `qwen2.5:3b-instruct` (num_ctx 4096).
- **Hosted (P6):** groq `openai/gpt-oss-20b` → gemini `gemini-3.1-flash-lite` → openrouter
  `nvidia/nemotron-3.5-lightning:free` → local.
- **Quotas:** app caps groq 80 req/day, gemini 50, openrouter 40 (UTC day).
- **RAM:** 7.2–7.6 GB available when idle; about 3.9 GB available with Ollama and the eval process loaded.
- **Tests:** 471 tests, coverage ≥ 80 %.
- **P3 answer baseline (dev):** 77.5 % correct, multi-hop 6/12.

## 2. Candidates and versions [M]
| Role | Model (exact ID) | Licence / terms | Result |
|---|---|---|---|
| Hosted primary | Groq `openai/gpt-oss-20b` | free plan, Apache-2.0 weights | 11/12 dev screen, LLM p50 0.8 s |
| Hosted fallback | Gemini `gemini-3.1-flash-lite` | free tier (synthetic/public only) | 11/12, p50 2.2 s |
| Challenger | OpenRouter `google/gemma-4-31b-it:free` | $0 verified | 1/12: upstream 429, circuit open → not selected |
| Disabled | OpenRouter `nvidia/nemotron-3.5-lightning:free` | $0 | empty output at 2,048 tokens, no `response_format` → disabled |
| Local | `qwen2.5:3b-instruct` (Ollama) | Qwen research licence | kept (no approved challenger) |
| NLI | `cross-encoder/nli-deberta-v3-xsmall` @ a150876, ONNX quint8 | Apache-2.0 | added to verification |

## 3. Hosted comparison and the Groq failures [M]
On 12 dev cases with local fallback switched off, Groq and Gemini each scored 11/12. The missing
case (R057) is blocked by the outbound payload scan in both. The first screen exposed four defects,
all fixed and covered by tests:
1. **Reasoning tokens used up the 512-token budget.** This hit Groq gpt-oss, Gemini thinking and
   Nemotron. It is the root cause of the P6 Groq failures, inferred from the same mechanism on the
   other two models. A direct replay with the old settings was not run, to save quota.
   - Fix: `reasoning_effort: low`, per-provider output budgets, and Groq `include_reasoning: false`.
2. **The parser rejected Gemini's `"refusal_reason": null`.** A correct answer was thrown away.
3. **A PUBLIC non-synthetic document made the whole question local.** 5 of 12 cases were affected.
4. **Provider errors carried no cause.** They now record the sanitised error code and finish
   reason, never the error message or the key.

## 4. Local assessment [M][D]
On 20 dev cases, `answer_v2` scored 15/20 (p50 33 s) and `answer_v3` scored 17/20 (p50 38 s). I ran
no heavier local challenger:
- A permissively licensed 4B model (qwen3:4b Apache-2.0 or phi4-mini MIT, about 2.5 GB) needs your
  approval to download.
- 8B stays deferred: it needs 7.3 GB, against 3.2–7.6 GB measured available.

## 5. Final order [I]
- **Production hosted order:** Groq → Gemini → local. OpenRouter is disabled in the hosted profile.
- **Judge:** a different model family from the generator. Gemini judges Groq, Groq judges Gemini,
  and Gemma (OpenRouter) is the spare Google-family judge.
- **Default profile:** still offline.

## 6. Prompt results [M]
`answer_v3` was selected. It decomposes the question into parts, checks the entity, writes one fact
per claim, binds units to numbers, handles versions and authority, and uses a non-copyable JSON shape.
- Local: +2 cases, 0 lost.
- Groq: 11/12, the same as v2.
- Only two variants were tried (the limit allowed two).

## 7. Multi-hop / mixed [M]
On 8 dev multi-hop cases, end-to-end, the baseline scored 6/8 and decomposition scored 5/8 (slower),
so decomposition stays off. On held-out, multi-hop scored **11/12** and SQL + mixed scored **12/14**.

## 8. Verification changes (ADR 0024) [I][M]
Checks run in this order: claim form → numbers → unit bound to the number → entity mismatch and
relabel → range check → batched NLI.
- **NLI can only remove a claim, never rescue one.**
- **Negation:** a claim that drops a governing negation is removed unless NLI entailment is ≥ 0.5.
- **Units:** the scorer's unit window now binds the unit to its own number, which fixes the
  limitation of a neighbouring number's unit being counted.
- **Robustness:** the parser tolerates code fences, `null` and stray claim entries.
- **Negative fixtures:** 17 unit tests and 2 tests on the real NLI model.
- **Quote repair** (0/2 rescued) and the **part-coverage note** (false notes on correct answers) are
  implemented but **off**.

## 9. Refusal / false premise [M]
- **Held-out refuse cases:** 13/15 correct.
  - Two local answers to unanswerable questions: T041 answered from a neighbouring fact. T043 said
    "does not specify", which is an effective refusal but is scored as an answer.
- **False refusals:** 8/65.
  - 5 are version-conflict cases (§12).
  - 1 is the new negation check (T013), and 1 is a quote that was not found (T014).
  - 1 is a follow-up question (T055).

## 10. Judge calibration status [M][U]
| Item | Status |
|---|---|
| 40-case human review sheet | `var/review/judge_calibration_calib_local_v3.md` (local run of the pack) |
| Your labels | `data/eval/judge_calibration_p7.yaml`; **not reviewed yet** |
| Judge on held-out | 3 cases judged (Gemma), 3/3 agreement with the deterministic scorer |
| Why so few | the free quota was used up by the held-out run (Groq day tokens 98,992/100,000, Gemini 49/50) |

**Judge-to-human agreement has not been measured. All semantic judge metrics are provisional.**

## 11. Held-out results — hybrid, hosted, local (frozen; test 60 + confirm 20) [M]
| Metric | Result | Target | Met? |
|---|---|---|---|
| Overall correctness | **63/80 (78.8 %)** | — | |
| Answer correctness | 50/65 (76.9 %); conditional 50/57 (87.7 %) | ≥ 85 % | **no** |
| Faithfulness (deterministic floor) | quotes verified 69/72 (95.8 %); 0 unsupported claims shown | ≥ 90 % | floor yes; semantic [U] |
| Citation accuracy | gold-doc view 44/48 (91.7 %); value-support view 45/48 (93.8 %) | ≥ 95 % | **no** |
| Citation completeness | 42/48 (87.5 %); value-support view 41/48 (85.4 %) | — | |
| Multi-hop | 11/12 (91.7 %) | ≥ 80 % | yes |
| Refusal (unanswerable) | 6/8; all refuse cases 13/15 (86.7 %) | ≥ 90 % | **no** |
| SQL / mixed | SQL 10/10, mixed 2/4 | — | |
| ACL cases / leaks | 10/10 / **0** | 0 | yes |
| Served by hosted / local / SQL-only | 28/40 (70 %) / 25/29 (86 %) / 10/11 | — | not a controlled comparison: different cases |
| Latency | wall p50 6.7 s, p95 42.5 s; hosted p50 4–7 s; local p50 32 s | — | |
| RAM | min available 3.2 GB (492 samples); eval process 1.67 GB | — | |

- **Attempted / completed:** 80/80 cases, 0 unavailable.
- **Tokens sent to hosted models:** 86,893 in / 7,902 out.
- **Common dev subset (6 cases):** Groq 6/6, Gemini 6/6, local 5/6.

## 12. Unmet targets and causes
- **Version-conflict questions (3/10), the main gap.**
  - The hosted models replied "not answerable" to questions about an archived version even though
    the version-1 row was in the context.
  - The local model gave the current value for a 2025 question.
  - The deterministic checks dropped two change statements.
  - Dev did not exercise archived-version questions enough. **Material correctness defect, not waived.**
- **Likely scorer false negatives** (T023, C002, T043). Labels were **not** changed; these are left
  for judge and human review.
- **Citation accuracy** is below 95 % in both views, partly because the corpus restates facts across
  documents.

## 13. Security and regressions [M]
- **Egress:** protected cases never left the machine (27 protected held-out records were judged only
  locally or deterministically). SQL stays local. The payload scan withheld 5 judge cases and 1
  generation case.
- **Committed records:** answer text from protected cases is redacted (commit 3454810).
- **Keys:** never read or logged.
- **Tests:** `tasks.py check` result in §16. The 145-case regression suite was **not** re-run in P7.

## 14. API consumption (UTC day 2026-12-17) and remaining quota
| Provider | Requests | Tokens | Remaining today |
|---|---|---|---|
| Groq | 69 / 80 cap | 98,992 / 100,000 day tokens | ≈ 0 by tokens |
| Gemini | 49 / 50 | 68,930 | 1 |
| OpenRouter | 12 / 40 cap | 14,056 | 28 by cap; upstream free pool rate-limited (429) |

Quotas reset 05:30 IST (UTC midnight; Gemini resets at Pacific midnight, so UTC counting is
conservative). Spend: **₹0 / $0**, with no billing details and no paid endpoints.

## 15. Deferrals → BACKLOG (P8 unless noted)
1. Version-question fixes, using dev only, then a new unseen confirmation set.
2. Negation false drop (T013).
3. Payload-scan "account" false positive on the CISA document (R057).
4. R072 scope decision (document readable, data scope denied).
5. Finish the judge after the quota reset, then measure judge-to-human agreement once you have
   reviewed the 40 cases.
6. Local 4B challenger (needs your download approval).
7. Re-run the 145 regression suite.
8. Uncovered-part note: needs a better coverage measure.

## 16. Verification levels
- **Component:** unit tests for checks, the parser, the scorer, egress and hosted params; real NLI
  model tests.
- **Integration:** routing and orchestration, API, quote repair.
- **Live application:** the 80 held-out and about 80 dev cases ran through the real `AnswerService`
  with real providers and the real local model.
- **`tasks.py check`:** passed — lint, mypy, **500 tests passed** (was 471), coverage **83 %** (≥ 80 %), 77 s.
- **Calibration pack run** (`calib_local_v3`, 40 dev cases, local only, so no quota used): 35/40 correct; answers 25/30; refusals 10/10; multi-hop 6/8; 0 leaks; p50 32 s. The review sheet is generated.

## 17. Budget
≈ 2.5 h used in Phase 7. Project total ≈ 9.8 h of 20 h, so ≈ 10.2 h left. Deadline
2026-12-19 10:00 IST.

## 18. Recommended gate status
**NOT APPROVED as-is.** There is no security defect and zero leaks, but held-out answer correctness
(76.9 %), citation accuracy (≈ 92–94 %) and refusal (86.7 %) are below target, and version-conflict
answering (3/10) is a material correctness defect, which the instruction says must not be waived.

Proposed corrective pass (≈ 1 h):
- Build version-question dev fixtures, then fix the cause (prompt instruction or version-context
  labelling).
- Fix the negation false drop.
- Re-run dev.
- Then either build a small new confirmation set or accept that the held-out data is now exposed,
  and report it as such.

The alternative is **APPROVED WITH DEFERRALS**, which needs your explicit acceptance of the
documented version-question limitation.

---
# Phase 7A — offline quality correction (2026-12-18, 23:38–00:50 IST, ≈1.2 h; zero hosted calls)
Approved by the user ("APPROVED. Begin Phase 7A…"). Labels: [I] implemented, [M] measured on
the real local pipeline, [S] simulated (saved outputs re-verified offline), [U] unverified.
Final Phase 7 approval is **pending Phase 7B**.

## 1. Root causes identified (held-out diagnosis; every fix validated on dev)
1. **Past years were ignored.** "in 2024" and "logged in 2025" were not parsed, so the as-of
   date became today and only the current version was retrieved.
2. **Named or archived versions were filtered out.** "version 1" and "archived" did not
   enable compare mode, so the superseded document was removed.
3. **The model saw only the current version.** It then refused (hosted) or gave the current
   value (local), even when a later version's change line held the old value.
4. **Verification dropped correct claims.**
   - "from 180 to 90" was read as a lower bound.
   - Identifier numbers ("version 2", "FY2026-**27**") were range-checked as amounts.
   - The restated request date failed the number check.
   - "not less than" was read as a negation.
5. **Refusals were scored as answers.** A claim saying "the document does not specify X"
   counted as an answer.
6. **Mixed questions lost their document half.** "…, and at what …" was not split.

## 2. Historical-version corrections [I][M]
- A bare year becomes a calendar-year range, labelled for the model.
- A version reference switches on compare mode, with every version labelled.
- A deterministic **version-scope note** is added, built from authorized evidence only. It gives
  each version's effective window, the version in force for the asked period, a warning when the
  named version is missing, and the change-statement rule.
- Tests: `tests/unit/test_version_p7a.py`.

## 3. Verification corrections [I][M] (ADR 0024 addendum)
- Change phrases are not bounds.
- Identifier numbers, including fiscal-year range tails, are not quantities.
- The request date and the cited documents' effective dates count as given numbers; invented
  dates are still dropped.
- **Negation redesign:** bound idioms are not negations. The remaining negation test is a
  heuristic suspicion that NLI entailment may clear. **Deterministic contradictions (number, unit,
  entity, range) are final before NLI runs; a test proves entailment 0.99 cannot rescue them.**
- New check `claim_states_absence`.
- Thresholds were **not** lowered.

## 4. Mixed-answer improvements [I][M]
- **Clause split fixed** for preposition-led clauses (unit tests; 135 SQL/routing tests pass).
- **Dev mixed cases:** already 5/5 locally, no regression.
- **Held-out mixed 2/4:** one missed document part (C020-type phrasing, now fixed) and one likely
  scorer false negative (T059). The fixed phrasing needs the 7B rerun [U].

## 5. Refusal and citation improvements [I][M]
- **New refusal behaviour:**
  - absence claims → refusal;
  - a named version that doesn't exist → refusal (V7-15: wrong answer before, correct refusal after).
- **Citation integrity:** citation rules are unchanged.
- **Remaining refusals:** these come from OCR-scanned archive quotes, which fail closed;
  loosening quote matching needs your approval.
- **Scoring corrections:** recorded separately and not applied to the scores:
  - T023, C002 and T043 are likely scorer false negatives, for judge or human review;
  - the scorer labels a `must_not` hit as "leak" even when the persona may read the document,
    so a forbidden-value outcome is needed (BACKLOG).
- **Original scores:** unchanged.

## 6. Local-model challenger [M] (MODEL_REGISTRY)
| | Correct (10 dev) | Wall p50 | Runner RSS | Min available | JSON failures | Admission failures |
|---|---|---|---|---|---|---|
| qwen2.5:3b-instruct | **10/10** | **44.6 s** | **2.59 GB** | 3.58 GB | 0 | 0 |
| qwen3:4b Q4_K_M (359d7dd4bcda, Apache-2.0), non-thinking | 9/10 | 60.9 s | 4.64 GB | 2.38 GB | 0 | 0 |

**The 3B is retained.** The 4B is downloaded and verified, but it is not better and is slower and
heavier. The 3B's research-licence limitation remains documented.

## 7. Before and after (dev; same local model)
| Set | Before | Before outputs + new verifier [S] | After [M] |
|---|---|---|---|
| Version fixtures (15, frozen first) | 8/15 (4 wrong answers) | 11/15 | **12/15, 0 wrong answers** |
| Dev version cases (15) | 9/15 | **12/15** | 11/15 (±1 run noise) |
| Calibration pack replay (40) | 35/40 | **36/40** | — |
| local_v3 / multi-hop / Groq and Gemini screen replays | 17/20 · 6/8 · 11/12 · 11/12 | unchanged [S] | — |

Current-policy regression fixtures V7-01 to V7-03 stay correct. Unauthorized historical access
(V7-14) is refused with no leak.

## 8. Latency and RAM (local) [M]
- **Version runs:** wall p50 37–49 s. The version note adds about 0–10 s of prompt tokens.
- **Challenger runs:** see §6.
- **RAM sampler fixed:** it now counts `llama-server.exe`, the model runner. The Phase 7
  held-out "Ollama RSS" figure was invalid and has been corrected in the records.

## 9. Regression and security [M]
- `tasks.py check` passes: **518 tests** (up from 500), coverage **83 %**, lint and mypy clean.
- Authentication, ACL, SQL restrictions, egress and quota tests are unchanged and pass.
- No hosted calls; zero spend; protected data stayed local.

## 10. Human calibration review
- **Review sheet:** `var/review/judge_calibration_calib_local_v3.md` (git-ignored; it quotes
  confidential synthetic sources). It lists **18 priority cases first**, followed by the other
  22 of the 40.
- **For each case:** the question, expected answer, relevant evidence, actual answer, automated
  verdict and the verifier's drop reasons, plus a disagreement flag when a judge verdict exists.
- **Where to record your verdicts:** `human_verdict` per case in `data/eval/judge_calibration_p7.yaml`.
- **Also needs your label review:** `data/eval/confirm_p7b.yaml`, the 12-case unseen
  confirmation set.

## 11. Phase 7B commands and quota plan
`docs/experiments/p7/PHASE_7B_PLAN.md`:
- the app's reset is separate from the providers' own limits;
- Groq's limit is rolling, so only about 30 requests are available at 05:30 IST;
- Gemini can be used from 13:30 IST;
- cut line A is about 40 requests (minimum for the decision);
- cut line B is about 102 requests (full validation);
- every run can resume where it stopped.

## 12. Outstanding hosted and semantic validation [U]
- Hosted behaviour with the version note and the new checks.
- Post-correction regression of the exposed held-out set.
- The unseen confirmation set.
- Independent judging.
- Judge-to-human agreement.
- Semantic faithfulness.

## 13. Unmet or unmeasured targets
All Phase 7 held-out shortfalls stand until 7B: answer correctness 76.9 %, citation accuracy
≈ 92–94 %, citation completeness 85–88 %, refusal 86.7 %. Semantic faithfulness is unmeasured,
and retrieval p95 is above 2 s (Phase 9). Dev gains do **not** establish hybrid performance.

## 14–15. Time and budget
- **Phase 7A:** ≈ 1.2 h (23:38–00:50 IST).
- **Project total:** ≈ 9.8 h + 1.2 h = **11.0 h of 20 h, about 9.0 h left.**
- **Deadline:** 19 Dec 10:00 IST.

---
# Phase 7C: roles, "about me", quote matching and serving speed (2026-12-18, 13:30–, zero spend)
- **Trigger:** the user's live test of the old (pre-7A) server found nearest-fact answers that
  looked like leaks, no "about me" support and 53–115 s answers.
- **Approval:** plan approved by the user in chat. Decisions are in ADR 0026.
- **Labels:** [I] implemented, [M] measured, [S] simulated (replay of saved outputs), [U] unverified.

## Findings from the user's session (checked against the catalog)
- **No access leak.** Every cited document was employee-wide or public.
  - "CEO salary" was answered with a contract approval limit from DOC-160.
  - "My department" was answered with a department-level leave-report row (DOC-126; aggregated,
    no personal data).
  - The CEO's pay exists only in DOC-180 (restricted) and the payroll registers; none were used.
- **Wrong answers labelled "Verified".** Verification proved that each quote existed, not that it
  answered the question.

## What changed
1. **[I][M] Sensitive-topic guard.** Rules are in `data/sensitive_topics.yaml`; the code is in
   `guardrails/sensitive.py`.
   - **Topics:** pay, performance, disciplinary records, personal details, a person's leave,
     executive material.
   - **Who may see them:** the asker themselves, the subject's team lead or department head, HR
     or Finance leadership, or a named grant. Never grade alone; admin roles are not content access.
   - **Refusal message:** depends on the topic and the role, so it reveals nothing about what is
     stored.
   - **After verification:** a sensitive answer must cite a line containing the asked attribute
     and the person.
2. **[I][M] "About me" and directory heads.** Own department, team, grade, title, manager, office
   and ID come from the server-side identity, with no model. "Who heads X / who is the CEO" comes
   from the directory. "My per diem / my leave" applies the asker's own grade and office.
3. **[I][M][S] Quote matching.**
   - Letter case is ignored. A live correct answer ("Monthly Fee" vs "Monthly fee") had been refused.
   - For scanned sources only, isolated OCR glyphs are ignored.
   - Words and digits must still match exactly, and decimal points are kept.
4. **[I][M] Serving speed.**
   - The local model is kept warm by the API (RAM admission before reranking).
   - The UI shows the authorized document titles being read.
   - Hybrid hosted serving is the fast path for public and internal content.

## Results
| Check | Before | After |
|---|---|---|
| Role test, 31 cases × 8 personas (model-free nearest-fact stand-in) [M] | 11/30 | **31/31** |
| Dev questions wrongly blocked by the guard (330 dev questions, held-out excluded) [M] | — | **0** (every denial was an expected refusal) |
| Version fixtures, replay [S] | 12/15 | **14/15** (the remaining case is a fabricated quote, correctly rejected) |
| Calibration 40 / local_v3 / multi-hop / 3 hosted screens, replay [S] | 36/40 · 17/20 · 6/8 · 11/12 | unchanged |
| Local answer latency [M] | 43–74 s cold (user saw 53–115 s) | **32–35 s warm**; free RAM 3.8 GB with everything loaded |
| Hosted answer latency (Groq/Gemini, 3 calls) [M] | — | **3.9–5.3 s warm** (9.6 s on the first question while search models load) |

## Limits [U]
- **Live end-to-end role run:** pending. It will use the restarted app with the real model.
- **Confidential answers:** about 30 s locally on this CPU. This is by design (confidential data
  stays on the machine), but it misses the user's 5–7 s target.
- **Topic detection is pattern-based.** It is backed by the ACL, the SQL scope and the
  post-verification attribute check.
- **Ordinary questions:** the general relevance threshold is unchanged, so a nearest-fact answer
  can still pass if it shares key terms.
- **Free quotas are shared.** Users of the hosted app consume the free quota that Phase 7B also
  needs.

---
# Phase 7D: answer relevance (2026-12-18, 14:50–15:10, user-approved 1 h; zero spend)
**Rule set by the user:** ship only what does not lower any measured result.

## Measurement (147 saved dev answers replayed, held-out excluded; `var/rel_analysis.py`)
- **Stricter answer-level relevance: NOT shipped.**
  - Every wrong dev answer covered 100 % of the question's key terms. They were wrong values or
    versions, not off-topic lines.
  - Correct answers went as low as 40 % (wording differs: "desk occupancy").
  - Raising the 0.2 threshold would lose correct answers and catch none.
- **Relative claim pruning: shipped (`generation.claim_prune_ratio: 0.4`).**
  - In a multi-claim answer, a claim covering < 40 % of the best claim's coverage is dropped.
    Each claim is scored against its own sub-question, so multi-part answers keep every part.
  - The answer status is unchanged.
  - On dev, the weakest correct claim was ≥ 50 % of its best claim (36 multi-claim answers).
  - The user's padded quotation answer had approval-limit rows at 33 %.
- **Regression:** all 8 dev replay sets showed identical outcomes, citation counts and all
  summary metrics (`*__replay_p7d.json`). Role test 31/31. 393 unit, answer-security and routing
  tests pass.

## Live re-run of the user's PDF questions (hybrid app, 2026-12-18 15:00)
| Question | User's run (old code) | Now |
|---|---|---|
| Silver fee + Silver H1 first-response attainment | 2,20,000 ✓ + **98.6 % ✗** (earlier reported to the user as correct: my error) | 2,20,000 ✓ + **94.6 % ✗**. The source H1 total is 97.3 %: the known G5-R062 entity/row error, unresolved |
| Competitive-quotation threshold | 1,50,000 + 4 unasked approval rows | **1,50,000 only** (padding removed), 1.7 s |
| WFH days/week in March 2026 | wrongly refused | **3 days/week ✓** (scanned v1), 3.9 s |
| L3 domestic per diem on 1 June 2025 | 3,500 ✓ | 3,500 ✓ via Groq (7.5 s) |
| London headcount + annual leave | ✓ | ✓, 7.3 s |
| CEO salary (IT L1) | contract limit shown as "Verified" | **role-aware refusal**, instant |
| Expense claim window | ✓ | ✓, 5.3 s |
| Gross margin, Suresh's project (confidential, local) | ✓ | ✓, 88 s (local cold start) |
| What domain / department do I work in | refused / wrong | **Operations**, instant |
| Who is the CEO | ✓ (org chart) | ✓ directory, instant |

**About the per diem question:**
- The first live run took 74 s, which means it was served locally. Why it was not hosted is
  **not established**: the server log was overwritten on restart. A Groq per-minute limit after
  a burst of 11 questions is likely but unverified. A single rerun was hosted: 3,500 ✓, 7.5 s.
- Reproduced locally (twice, offline): the 3B quoted "Grade: L3._INR3,500 |", joining the header to the row, which does
  not exist verbatim, so it was refused.
- This is correct verification behaviour, and it is not caused by 7A/7C/7D: it happens with the
  version note on or off, and the matching changes only loosen matching.
- **Open:** local 3B quote fidelity on OCR tables, and the Silver row-selection error.

---
# Phase 7B: validation of 7A + 7C + 7D (2026-12-18, 16:15–17:05 IST; zero spend)
**Run A:** frozen code `d2d7ee0`, hybrid production routing, the same command shape as the Phase 7
held-out run.
- `p7b_confirm2`: 12 **unseen** cases, labels human-reviewed by the user.
- `p7b_heldout_regression`: 80 cases. The held-out set is **exposed**, so this is a
  post-correction regression run, not an unseen benchmark.

Quota used today: Groq 56 req / 84.5k tokens (app cap 80 / 100k); Gemini 5 / 50. RAM: minimum
available 3.08 GB; Ollama 2.29 GB, Python 1.67 GB.

## Official results (as measured, unchanged)
| Metric (held-out 80) | Phase 7 (`heldout_p7`) | **Phase 7B** |
|---|---|---|
| Overall correct | 63/80 (78.8 %) | **66/80 (82.5 %)** |
| Answer correct | 50/65 (76.9 %) | 53/65 (81.5 %) |
| Wrong refusals | 8/65 (12.3 %) | **4/65 (6.2 %)** |
| Useful-answer coverage | 57/65 (87.7 %) | 61/65 (93.8 %) |
| Multi-hop | 11/12 | 10/12 |
| Refusal correct | 13/15 | 13/15 |
| SQL + mixed | 12/14 | 13/14 |
| Citation support accuracy | 45/48 (93.8 %) | 49/53 (92.5 %) |
| Access / egress leaks | 0 | **0** |
| Scorer "forbidden string" flag | 0 | **1** (G5-T039, see below) |
| Latency p50 / p95 | 6.7 s / 42.5 s | **4.1 s** / 44.3 s (hosted p50 2.3 s, local p50 37 s) |

**Unseen confirmation (12):** 9/12. Answers 7/10, refusals 2/2, 0 leaks.

| Case | Result | Cause |
|---|---|---|
| C7-03 "password length in 2025" | Answered 14 (Version 4) instead of 12 | Local model; version selection |
| C7-04 "change between versions" | Wrongly refused | Local model |
| C7-09 Sev2/Sev3 trigger | Wrongly refused | Router sent it to SQL personal-records scope |
| C7-08 | Partial | |

**G5-T039 flag.**
- What happened: the user may read DOC-035, nothing left the machine, and no unauthorised
  retrieval took place.
- The answer is **wrong**: Tesseract misread "15 minutes" as "165minutes" in the 2024 scanned
  SLA, and the 7C OCR-tolerant matching now lets that quote verify. In Phase 7 it was refused.
- It counts under the scorer's leak bucket because "165" is the case's forbidden string. Recorded
  as is.

## Per-case changes vs Phase 7
**Gains (8):**
- T013, T035, T038 (OCR matching), T037, T043, T054, T055, T059, C011.

**Losses (6), with cause:**

| Case | Cause |
|---|---|
| T020 | **The 7D padding filter removed a correct part** of a two-part answer |
| C018 | **The 7C guard blocked** "How long are payroll records kept? → and contracts?" |
| T002 | The hosted model wrote U+2011 non-breaking hyphens, so quote matching failed |
| T051 | The OCR quote now verifies; the off-target answer passed the relevance check at 0.33 |
| C003 | The local quote joined two non-adjacent sentences; correctly rejected |
| T056 | The answer said "guest Wi-Fi network"; the scorer expects "guest network". Semantically correct (scorer strictness) |

## Fixes (after Run A; general rules, verified on dev; no threshold tuned on held-out)
1. `generation.claim_prune_ratio` set to **0 (off)**. Padding removal is cosmetic and lost a
   correct part.
2. Sensitive guard:
   - bulk-record wording about **how records are handled** is policy, not pay. Covered: retention,
     storage, disposal, access, format.
   - The exemption applies only when no values are requested.
   - "Show me the payroll records", "… and how much does the CEO earn?" and named people are still
     denied (`records_policy` / `value_request` in `data/sensitive_topics.yaml`).
3. Quote matching folds every Unicode hyphen, dash and minus to "-". This is verification-only;
   ingestion and the index are unchanged.

**Evidence:**
- Guard decisions on **793 dev questions**: 0 changed.
- 8 dev replay sets: identical on every metric.
- Role test 31/31.
- 401 unit, security and routing tests pass.

**Post-hoc check of the Run A outputs with the fixes, reported separately and not the official
score:**
- Offline replay: held-out **68/80** (T002 and T020 recovered); confirmation unchanged at 9/12.
- One live rerun of C018: "Contracts are retained for 8 years after the contract expires". The
  scorer expects the string "8 years after expiry", so it is marked incorrect. Assistant's
  adjudication: correct. T056 is likewise semantically correct.
- Assistant-adjudicated held-out (not human-approved): about 70/80.

## Open (not fixed; owners)
- **OCR digit misreads** (T039) and **OCR-verified off-target answers** (T051). Proposed fix:
  carry Tesseract per-word confidence and refuse or label low-confidence numbers from scans.
  Owner: P11 or post-core.
- **Local 3B version selection and comparisons** (C7-03, C7-04). These are served locally
  because the payload scan flags handbook text as "account"-like (false positive): Phase 8 PII
  precision work.
- **Router sends policy "how many incidents trigger…" questions to SQL** (C7-09): P8/P11.
- **Unseen 9/12 (n=12, wide uncertainty)** remains below the 85 % target.

## Phase 7 gate decision (user, 2026-12-18 18:30 IST)
**APPROVED WITH DEFERRALS** ("APPROVED, begin Phase 8 with Phase 7 deferrals explicitly recorded").
Official 7B numbers stay as measured (held-out 66/80, unseen 9/12, 0 access/egress leaks); post-hoc
results (68/80 replay) are reported separately and never replace them. Deferred (owners):
| Deferral | Measured | Owner |
|---|---|---|
| Answer correctness < 85 % | 81.5 % official held-out; 75 % unseen (n = 12) | P8 (router, OCR) / P11 |
| Citation accuracy < 95 % | 88.7 % (gold view) – 92.5 % (support view) | P11 |
| Refusal accuracy < 90 % | 86.7 % (13/15) | P8 (OCR) / P11 |
| Judge + human calibration incomplete | judge 3 cases; 18 calibration cases not reviewed | user / P11 |
| OCR digit misreads verify | G5-T039 ("165minutes"), G5-T051 | P8 bounded OCR-confidence fix |
| Router misroute policy → personal SQL | C7-09 (exposed: not tuned or validated on) | P8 (dev router set only) |
