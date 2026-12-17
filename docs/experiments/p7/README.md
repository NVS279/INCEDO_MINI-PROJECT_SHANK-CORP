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
| `screen_v3_groq` | gpt-oss-20b | 12 | see §2b | | |

Local v2 failures: placeholder `"..."` quotes (R038, R059), one part of a two-part question
answered (R029), CFO limit missing (R066), aggregate over two leave rows (R002: model summed
2 + 5 = 7 → correctly dropped; an aggregate belongs to the SQL route). One further v2 failure
(R007) was a false drop by the first version of the new negation check — fixed before the
replay (negation must govern a word the claim uses).

## 3. Common subset — local vs hosted (6 eligible cases, not a controlled population claim)
| Model | Correct | Wall p50 |
|---|---|---|
| Groq gpt-oss-20b (v2) | 6/6 | ~2 s |
| Gemini 3.1-flash-lite (v2) | 6/6 | ~3–4 s |
| Local qwen2.5:3b (v3) | 5/6 (R029 multi-part) | ~40 s |
