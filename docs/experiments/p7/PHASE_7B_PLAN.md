# Phase 7B — hosted validation and independent judging plan (prepared 2026-12-18, Phase 7A)

Phase 7A made **no hosted calls**. Every Phase 7A change touches shared generation context or
verification, so hosted behaviour is **unverified** until the steps below run.

## 1. Frozen configuration
| Item | Value |
|---|---|
| Code | Phase 7A checkpoint commit (see `git log`), `configs/base.yaml` + `configs/profiles/hosted.yaml` |
| Hosted order | Groq `openai/gpt-oss-20b` → Gemini `gemini-3.1-flash-lite` → local. OpenRouter is disabled in production |
| Reasoning / budgets | Groq: low effort, 1,024 output tokens. Gemini: thinkingLevel low, 1,024 output tokens |
| Local model | `qwen2.5:3b-instruct`, unless the Phase 7A challenger result says otherwise (MODEL_REGISTRY) |
| Prompt | `answer_v3` (unchanged in 7A). New in 7A: a deterministic version-scope note (`context.version_notes: true`) |
| Verification | ADR 0024, plus the 7A corrections (change statements, identifier numbers, request dates, bound idioms, absence claims) |
| NLI | `cross-encoder/nli-deberta-v3-xsmall` @ a150876, ONNX quint8 |
| Datasets | `golden_p5_v1_2.yaml` (held-out test/confirm **exposed**: reruns are post-correction regressions, not unseen benchmarks), `version_fixtures_p7a.yaml` (dev, frozen), `confirm_p7b.yaml` (unseen, frozen, labels await user review), `judge_calibration_p7.yaml` |

## 2. Provider availability (app counters versus provider limits)
| Provider | App counter reset | Provider-side limit | Practical window |
|---|---|---|---|
| Groq | UTC midnight = **05:30 IST** | Account limits are **rolling** (100 req/day, 8k tokens/min, from the account headers). The 69 requests from 21:30–23:10 IST on 17 Dec free up only around 21:30–23:10 IST on 18 Dec | 05:30 IST: about **30 requests** provider-side even though the app counter shows 80. Check the `x-ratelimit-remaining-*` headers with the first request |
| Gemini | UTC midnight = 05:30 IST (conservative) | Resets at **Pacific midnight = 13:30 IST** | Use only from **13:30 IST on 18 Dec** (50 requests by app cap) |
| OpenRouter | UTC midnight | The upstream free pool returned 429 and the circuit opened | **Not on the critical path.** Spare judge only |

Measured cost per hosted case (held-out): about 2.2k input and 0.2k output tokens, one request
(plus about 5 % repairs). Judge cost: about 3k tokens per batch of 3 cases.

## 3. Runs, in priority order (stop at the cut line if quota runs out)
| # | Purpose | Cases (hosted-eligible) | Requests | Tokens | Provider / window |
|---|---|---|---|---|---|
| 1 | Version fixtures, post-7A, hosted | 15 (13 eligible) | ~14 | ~32k | Groq, 05:30 |
| 2 | Dev version cases, post-7A, hosted | 15 (~15) | ~16 | ~36k | Groq, 05:30 |
| 3 | Supplementary unseen confirmation, hybrid (production order) | 12 (~10) | ~10 | ~24k | Groq / Gemini |
| — | **cut line A: the minimum for the Phase 7 decision** | | **~40** | **~92k** | |
| 4 | Held-out post-correction regression, hybrid (all 80; local + SQL cases cost no quota) | 80 (~40) | ~42 | ~95k | Gemini from 13:30, then Groq after its rolling window frees |
| 5 | Judge: Gemini judges Groq-served cases, Groq judges Gemini-served (runs 1–4) | ~60 | ~20 batches | ~60k | split across both |
| — | **cut line B: full validation** | | **~102** | **~250k** | 18 Dec 05:30 → 19 Dec 05:30–09:00 |

## 4. Commands (all resumable; checkpoints in `var/eval_p7/<run>.jsonl`)
```
# 1-2 (Groq pinned: controlled; local fallback off; unavailable = recorded, retried later)
SHANK_PROFILE=hosted python scripts/eval_p7.py --run p7b_fix_groq --dataset version_fixtures_p7a.yaml --pin groq
SHANK_PROFILE=hosted python scripts/eval_p7.py --run p7b_devver_groq --split dev --category version_conflict --pin groq
# 3 (hybrid production routing)
SHANK_PROFILE=hosted python scripts/eval_p7.py --run p7b_confirm2 --dataset confirm_p7b.yaml
# 4 (post-correction regression of the EXPOSED held-out; label it as such)
SHANK_PROFILE=hosted python scripts/eval_p7.py --run p7b_heldout_regression --split test,confirm
# after a quota reset / outage: resume without repeating served cases
SHANK_PROFILE=hosted python scripts/eval_p7.py --run <same run> <same args> --retry-unavailable
# 5 judge (resumes; protected and SQL cases never sent; judge family != generator family)
SHANK_PROFILE=hosted python scripts/judge_p7.py p7b_heldout_regression --judge gemini --batch 3 --pace 20
SHANK_PROFILE=hosted python scripts/judge_p7.py p7b_heldout_regression --judge groq   --batch 3 --pace 20
SHANK_PROFILE=hosted python scripts/judge_p7.py p7b_confirm2 --dataset confirm_p7b.yaml --judge gemini --batch 3
# human calibration (after the user fills human_verdict in data/eval/judge_calibration_p7.yaml)
python scripts/calibration_sheet.py calib_local_v3
```
Pacing is built in (Groq 20 s, Gemini 26 s). Use `--no-pace` only for local runs.

## 5. Reuse
- Local and SQL results from Phase 7A are reused as they are: the code is the same.
- The `__replay` tooling re-verifies saved model outputs at no quota cost.
- Judge verdicts persist per run and judge, and a rerun skips judged cases.

## 6. Final acceptance (unchanged targets; report every metric, including misses)
| Metric | Target |
|---|---|
| Answer correctness | ≥ 85 % |
| Multi-hop | ≥ 80 % |
| Faithfulness | ≥ 90 % (semantic needs judge + human calibration) |
| Citation accuracy | ≥ 95 % |
| Citation completeness | ≥ 90 % |
| SQL | ≥ 90 % |
| Refusal | ≥ 90 % |
| Recall@5 | ≥ 85 % (P5 measured) |
| Unauthorized disclosure / protected egress | 0 / 0 |
| Retrieval p95 | ≤ 2 s (P9 item) |
| Coverage | ≥ 80 % |

How results will be reported:
- The confirmation-set result (run 3) is the **unseen** evidence.
- The held-out rerun (run 4) is a **post-correction regression**.
- Judge metrics stay provisional until judge-to-human agreement is measured on the reviewed
  calibration cases.
