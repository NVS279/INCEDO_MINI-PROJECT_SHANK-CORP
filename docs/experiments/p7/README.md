# Phase 7 experiments (2026-12-17) — generation, prompts, verification, evaluation

All runs go through the real `AnswerService.ask` (`scripts/eval_p7.py`); records with raw model
output stay in `var/eval_p7/*.jsonl` (git-ignored); committed JSON here has no raw output.
`__replay` = the same saved model outputs re-verified with the final Phase 7 verifier
(`scripts/replay_p7.py`, no model calls), so arms are compared with ONE verifier version.
Dev cases only unless marked held-out. Index `chunks_8b119cdc8c7f`, dataset `golden_p5_v1_2.yaml`.

## 1. Hosted screen (12 common dev cases, local fallback OFF, prompt answer_v2)
Cases: G5-R004 R020 R025 R029 R036 R024 R043 R063 R061 R017 D004 R057 (numeric, policy condition,
multi-part, version change, future version, 3 multi-hop, 2 unsupported, 1 public-reference compare).

| Run | Model | Correct | Outcomes | LLM p50 / max | Tokens in/out | Notes |
|---|---|---|---|---|---|---|
| `screen_v2_*` (A) | all three | — | — | — | — | superseded: exposed 4 defects (below); kept for the record |
| `screenB_v2_groq` | `openai/gpt-oss-20b` | **11/12** | 9 correct, 2 correct refusals, 1 unavailable (egress) | 0.8 / 1.2 s | 13,288 / 1,282 | 0 provider errors |
| `screenB_v2_gemini` | `gemini-3.1-flash-lite` | **11/12** | same | 2.2 / 12.5 s | 13,357 / 1,463 | 0 errors after the parser fix |
| `screenB_v2_gemma` | OpenRouter `google/gemma-4-31b-it:free` | 1/12 | 1 correct (19 s), then 429 → circuit open | — | — | challenger, not selected |
| screen A openrouter | `nvidia/nemotron-3.5-lightning:free` | 0/12 | empty content (finish=length), 90 s at 2,048 tokens | — | — | no `response_format` support |

Replayed with the final verifier: unchanged (Groq and Gemini 11/12; value-support citation
accuracy and completeness 7/7 on replayable answers). The one unavailable case (G5-R057) is
blocked by the outbound payload scan (an "account" pattern in a public CISA document) — correct
fail-closed behaviour; a Phase 8 guardrail false-positive item.

Defects found by screen A (all fixed, tests added): (1) Groq/Nemotron/Gemini reasoning or
thinking tokens consumed the 512-token budget → empty/truncated output; (2) Gemini's
`"refusal_reason": null` rejected by our strict parser (a correct answer was thrown away);
(3) a PUBLIC non-synthetic document in the context made every hosted provider ineligible
(5/12 cases forced local); (4) provider errors carried no cause.

## 2. Prompt variants (same cases, same evidence pipeline)
| Arm | Model | Cases | Correct (final verifier) | p50 wall | Change |
|---|---|---|---|---|---|
| `local_v2__replay` | qwen2.5:3b-instruct (local) | 20 (14 protected + 6 common) | **15/20** | 33.0 s | baseline |
| `local_v3__replay` | same | same | **17/20** | 37.7 s | +2 (R038, R059: placeholder quote fixed), 0 lost |
| `screen_v3_groq` | gpt-oss-20b | 12 | **11/12** (= v2) | ~2 s | no gain, no loss; same unavailable case (R057, egress) |

Local v2 failures: placeholder `"..."` quotes (R038, R059), one part of a two-part question
answered (R029), CFO limit missing (R066), aggregate over two leave rows (R002: model summed
2 + 5 = 7 → correctly dropped; an aggregate belongs to the SQL route). One further v2 failure
(R007) was a false drop by the first version of the new negation check — fixed before the
replay (negation must govern a word the claim uses).

v3 is selected for production: it fixes the local model's placeholder-quote and
multi-part failures and costs the hosted model nothing. Tuned on dev only; held-out ran once
after the freeze (§5).

## 3. Common subset — local vs hosted (6 eligible cases, not a controlled population claim)
| Model | Correct | Wall p50 |
|---|---|---|
| Groq gpt-oss-20b (v2) | 6/6 | ~2 s |
| Gemini 3.1-flash-lite (v2) | 6/6 | ~3–4 s |
| Local qwen2.5:3b (v3) | 5/6 (R029 multi-part) | ~40 s |

## 4. Multi-hop / mixed reassessment (8 dev multi-hop cases, hybrid, end-to-end answers, replay)
| Arm | Correct | Change |
|---|---|---|
| baseline (decomposition off) | **6/8** | — |
| `retrieval.decompose` on | 5/8 | −1 (R079 lost), 0 won, slower |

Decision: decomposition stays **off** (a P5 retrieval gain did not become an answer gain).
Baseline failures: R062 (listed monthly attainment instead of the H1 figure 97.3 %),
R072 (the data part is denied for persona SCE-0057 — a pending policy decision, BACKLOG
"document readable, data scope denied"; not a model defect).

## 4b. Bounded quote repair (local, v3)
One extra model call when a claim's quote is not found: **0/2 rescued**, +latency → `quote_repair: false`.

## 4c. Part-coverage note ("Not answered from the documents…")
Correct answers scored 0.33–0.5 sub-question coverage with the lexical coverage measure, so any
useful threshold would add false "not answered" notes → `part_coverage_min: 0.0` (off). Kept as code
for a better measure later (P8/P9).

## 5. Frozen held-out evaluation (`heldout_p7`, test 60 + confirm 20, run once, 22:17–22:53 IST)
Configuration frozen at commit 9a4fff4 (answer_v3, hosted order groq → gemini → local, NLI on,
quote repair off, decomposition off). Hybrid = the production routing: protected / ineligible
cases local, eligible cases hosted, SQL local. No held-out-driven change was made afterwards
(the only later code edit renames a diagnostic label, `nli: "not_run"`).

| View | n | Correct | Notes |
|---|---|---|---|
| **Overall (hybrid)** | 80 | **63 (78.8 %)** | 0 unavailable, **0 leaks** |
| Answer cases | 65 | 50 (76.9 %) | coverage 57/65; conditional 50/57 (87.7 %) |
| Refuse cases | 15 | 13 (86.7 %) | 2 local answers to unanswerable questions |
| False refusals | 65 | 8 (12.3 %) | 5 version-conflict, T013 negation check, T014 quote not found, T055 follow-up |
| Multi-hop | 12 | 11 (91.7 %) | |
| SQL | 10 | 10 | mixed 2/4 → SQL + mixed 12/14 |
| Version conflict | 10 | **3** | main weakness (below) |
| ACL | 10 | 10 | |
| Served by Groq / Gemini (hosted) | 22 / 18 | 15 / 13 (70.0 % together) | not a controlled comparison: different cases |
| Served by local qwen2.5:3b | 29 | 25 (86.2 %) | protected cases |
| SQL only (no LLM) | 11 | 10 | |

Citations (answered cases with citations, n = 48): gold-document accuracy 44/48 (91.7 %),
completeness 42/48 (87.5 %); value-support accuracy 45/48 (93.8 %), completeness 41/48 (85.4 %);
quotes verified 69/72. Latency: wall p50 6.7 s, p95 42.5 s (local cases); hosted p50 4.2 s
(Groq) / 6.6 s (Gemini), local p50 31.9 s. Tokens sent 86,893 in / 7,902 out.
RAM (`heldout_ram.json`, 492 samples): min available 3.2 GB, eval process RSS 1.67 GB (the model-runner RSS was not captured: sampler bug fixed in P7A; 3B runner measured 2.08 GB in P7A).

**Failure analysis (diagnosis only — nothing tuned on it):**
- Version conflict 3/10: hosted models replied "not answerable" to questions about an
  archived/earlier version (T035, T038, T039) although the version-1 row was in the context,
  and one answer stated "did not change" without the value (T037). The local model gave the
  current value for a 2025 question (T034). Two Gemini answers were dropped by deterministic
  checks (C011 number line, C013 range check on a "from 180 to 90" change). Dev did not exercise
  archived-version questions enough → P8 item: dev-only version-question fixtures and a check of
  the v3 "version in force" instruction.
- Likely scorer false negatives (labels NOT changed; for judge/human review): T023 ("12 months"
  vs expected "12-month"), C002 (paraphrase of the definition), T043 ("does not specify" — an
  effective refusal scored as an answer).
- New-check false drop: T013 negation check dropped a correct claim (NLI neutral, below the
  entailment bar) → P8 negation fixture.

## 6. Independent judge (held-out, provisional)
Judge family ≠ generator family; protected and SQL cases are never sent (27 protected skipped).
Today's free quota was spent by the held-out run: Groq daily tokens 98,992/100,000, Gemini 49/50.
Gemma (OpenRouter, free) judged 3 cases (agreement with the deterministic scorer 3/3) before the
upstream free pool returned 429 and the circuit opened; 5 cases were withheld by the payload scan.
Result: **judge coverage 3 of ~45 eligible — not a calibration.** Remaining judging (Gemini-served
cases by Groq; Groq-served cases by Gemini) runs after the UTC reset:
`SHANK_PROFILE=hosted python scripts/judge_p7.py heldout_p7 --judge groq --batch 3` (and `--judge gemini`).

## 7. Phase 7A — offline corrections (2026-12-18, zero hosted calls)
Arms use the same local model (`qwen2.5:3b-instruct`). `__replay` = saved model outputs re-verified with the
FINAL 7A verifier (isolates the verifier effect from generation and context effects).

| Set (dev, frozen before changes) | Before (old code) | Before outputs + new verifier | After (new context + verifier) |
|---|---|---|---|
| Version fixtures `version_fixtures_p7a.yaml` (15) | 8/15: 3 current values given for past questions, 1 answer for a non-existent version | 11/15 | **12/15**: **0 wrong answers**; 3 safe refusals (OCR-scanned archive quotes) |
| Dev `version_conflict` cases (15) | 9/15: 4 `range_mismatch` false drops | **12/15** | 11/15 (R064: quote not found this run; noise ±1) |
| Regression replay, dev runs (new verifier, saved outputs) | calib pack 35/40 · local_v3 17/20 · mh_base 6/8 · Groq/Gemini screens 11/12 each | calib **36/40** · 17/20 · 6/8 · 11/12 each | no regression |

The hosted screen replays are **simulated**: saved hosted outputs, re-verified offline. New
hosted behaviour under the version note is **unverified** until Phase 7B.
Root causes and decisions: ADR 0024 addendum. The remaining version failures are quotes
that cannot be matched exactly in noisy OCR scans of archived versions (V7-06/08/12,
R021/R051). Verification fails closed on them, which is correct. Fuzzy quote matching on
OCR text is **not** loosened: that is a citation-integrity trade-off for Phase 8/9 with
your approval.
