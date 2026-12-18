# Model & provider registry
Rule: **no measured result ⇒ not run.** Status values: measured · pending · blocked · disabled.

## Local models (Ollama 0.40.19, CPU only, loopback)
| Model | ID / quant | Licence | Status | Measured (Phase 0 smoke, 10 prompts, num_ctx 2048, temp 0) |
|---|---|---|---|---|
| `qwen2.5:3b-instruct` | 357c53fb659c · Q4_K_M · 3.09B · 1.9 GB download · 32K ctx | **Qwen RESEARCH LICENSE** (non-commercial research/evaluation only; commercial use needs an Alibaba Cloud licence; "Built with Qwen" attribution if a derived model is distributed) | **measured · provisional answer model (kept by user decision 2026-12-04 for this non-commercial prototype; final choice = Phase 7 bakeoff)** | Score **9/10** in both runs (same failure S09); cold load 4.8–5.2 s; latency p50 2.65–2.83 s, max 11.1 s (first prompt incl. load); generation 12.1–16.6 tok/s (median 12.9–13.3); peak Ollama-tree RSS **2.02 GB** (run 2; run 1 RSS invalid — sampler bug, fixed); min system available 4.58–4.69 GB; unload verified (`ollama ps` empty, RAM recovered to 6.72 GB); no errors, no swapping observed (swap 0.17 GB) |
| `qwen3:4b` (P7A challenger, user-authorised download 2026-12-17) | 359d7dd4bcda · Q4_K_M · 4.0B · 2.5 GB · 262K ctx (Ollama manifest) · hybrid thinking | **Apache-2.0** (licence layer in the Ollama manifest) | **not selected** (P7A: 9/10 vs 10/10, 37 % slower, +2 GB) | see "Phase 7A local challenger" |
| `llama3:latest` (8B) | 365c0bd3c000 · 4.7 GB | Meta Llama 3 Community Licence (licence layer in manifest; not shown on Ollama page) | **deferred — unsafe on this session's RAM** | Admission lock refused before loading: need 7.30 GB (5.3 est. + 2.0 reserve), had 6.66 GB. Re-run from Claude Code CLI (frees ~2 GB used by Claude Desktop) |
| `mxbai-embed-large:latest` | 468836162de7 · 669 MB | Apache-2.0 (per Ollama library; verify) | pending | Not in spec candidates; Phase 2 only via ADR |

Evidence: `var/benchmarks/llm_smoke_qwen2.5_3b-instruct_20261204T0622*.json` (git-ignored, regenerable with
`python scripts/tasks.py bench-llm --model qwen2.5:3b-instruct --est-ram-gb 2.8`).

**Phase 1 measurement (exp_001 run 4, 44 grounded-answer cases, num_ctx 4096, temp 0):** correct
26/31, correct refusals 12/12, 0 leaks, quote verification 0.93; latency p50 30.7 s, p95 65.7 s;
prompt eval ~37 tok/s (718–2,449 prompt tokens); Ollama tree peak RSS **3.58 GB** (`/api/ps`
reports 2.02 GB); cold load ≤ 2.8 s. Not bit-stable across runs on CPU (P1-008 passed in run 2,
failed in run 4).

**Smoke failure S09:** asked the referral bonus "as of 2026-12-01" with both v2 (current) and v3
(future-effective) in context; model answered NOT IN CONTEXT instead of INR 75,000 — date/version
reasoning is weak at 3B → Phase 3 version filtering must happen in retrieval code, not in the model.

**Licence consequence:** Qwen2.5-3B is acceptable for this non-commercial evaluation prototype, but is
**not** a safe default for any commercial/company deployment. Phase 7 bakeoff must include a
permissively licensed small model (e.g. Llama 3.2 3B under its community licence, or an Apache-2.0
model) and the 8B reference.

Ollama server settings used (names verified on docs.ollama.com/faq, 2026-12-04):
`OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_QUEUE=8`, `OLLAMA_KEEP_ALIVE=2m`,
`OLLAMA_HOST=127.0.0.1:11434`; unload via `keep_alive: 0` / `ollama stop`. Default context is 4096; we pass `num_ctx`.

## Retrieval / OCR models (downloaded only by `python scripts/tasks.py fetch-models [--embedders all]`)
Pins live in `configs/embedders.yaml`; after download the resolved HF revision is compared with the
pin (all four matched on 2026-12-04). Measured on the 40-doc corpus, 76-case dev set, fixed 256/26
chunks, prefix on (exp_005, retrieval only, one process per model, query RAM = cached-index run).

| Model | Pin (HF repo @ rev) | Disk | Licence | Limit | Status | MRR / R@5 | Query p50 / p95 | Query RAM | Index build (225 chunks) |
|---|---|---|---|---|---|---|---|---|---|
| `BAAI/bge-small-en-v1.5` (INT8, 384-d) | `Qdrant/bge-small-en-v1.5-onnx-Q` @ `aa8f8b06` | 65 MB | MIT | 512 | **measured · selected (production)** | 0.848 / 0.957 | 15 / 18 ms | 0.29 GB | 8.5 s, 0.44 GB |
| `BAAI/bge-base-en-v1.5` (INT8, 768-d) | `Qdrant/bge-base-en-v1.5-onnx-Q` @ `199291fd` | 209 MB | MIT | 512 | measured · not selected | 0.855 / 0.957 | 41 / 47 ms | 0.66 GB | 76 s, 1.02 GB |
| `nomic-embed-text-v1.5` (INT8, 768-d, `search_query:`/`search_document:`) | `nomic-ai/nomic-embed-text-v1.5` @ `e9b67630` | 132 MB | Apache-2.0 | 8192 | measured · not selected | 0.853 / 0.957 | 27 / 32 ms | 0.33 GB | 46 s, 1.78 GB |
| `bge-m3` dense (INT8 Xenova export, 1024-d, CLS) | `Xenova/bge-m3` @ `4de13258` | 559 MB | MIT | 8192 | measured · quality reference, not selected | 0.831 / 1.000 | 42 / 51 ms | 1.22 GB | 120 s, 2.24 GB |
| `all-MiniLM-L6-v2`, `multilingual-e5-small` | — | — | Apache-2.0 / MIT | 256 / 512 | **not fetched**: no identified need (English-only corpus; bge-small already the small option) | — | — | — | — |

bge-m3 parity: this is the INT8 ONNX **dense** head only (no sparse/ColBERT outputs), so parity with
the FP32 reference model is **unverified**; it is used here as a quality reference, not a claim
about BGE-M3. None of the quality differences is statistically significant (paired bootstrap,
`docs/experiments/exp_005.md`); cost differences are large and consistent.

## Rerankers (Phase 3; `configs/rerankers.yaml`, fetched by `tasks.py fetch-models --rerankers all`)
| Model | Pin (HF repo @ rev) | Disk | Licence | Status | MRR (pool 20) | p50 / p95 | Peak RAM |
|---|---|---|---|---|---|---|---|
| `Xenova/ms-marco-MiniLM-L-6-v2` | @ `a0914435` | 92 MB | Apache-2.0 | measured · fallback (pool 10: MRR 0.853, p95 1.1 s) | 0.852 | 1.1 / 1.6 s | 0.80 GB |
| `BAAI/bge-reranker-base` | @ `2cfc18c9` | 1.1 GB (approved) | MIT | measured · not selected (gain n.s., too slow) | 0.863 | 6.5 / 51 s | 2.05 GB |
| `bge-reranker-v2-m3` INT8 | `onnx-community/bge-reranker-v2-m3-ONNX` @ `6f5ff652` | 590 MB | Apache-2.0 | **measured · selected: pool 5, 256-token pairs → MRR 0.895, p50 1.42 / p95 2.00 s, 1.30 GB** (ADR 0015); idle balanced benchmark p95 1.78 s; in-run beside the LLM p95 2.0–2.8 s (exp_017/019) | 0.903 | 9.4 / 57 s | 1.73 GB |
| `bge-reranker-v2-m3` fp32 | same repo/rev | 2.3 GB (approved) | Apache-2.0 | measured · quality reference only (parity with INT8) | 0.904 | 19.5 / 30 s | 2.39 GB |

Chunkers semantic / parent-child / fixed_256 and embedders BGE-base, BGE-M3 and Nomic (tables above):
**not selected on current development corpus; pending larger-corpus re-evaluation** (Phase 5 item 5).

### OCR
| OCR | Pin | Licence | Status | Measured |
|---|---|---|---|---|
| **Tesseract 5.5.0** (system CLI, user install; version recorded per document) | binary version in parse/idempotence key | Apache-2.0 | **measured · default OCR (ADR 0010)** | WER 1.7–5.9 % on 4 scans, 1.1–2.7 s/doc; TSV decoded as UTF-8 since ocr-2.2 (Phase 3 mojibake fix) |
| RapidOCR det/cls PP-OCRv4 + English rec `PP-OCRv3` | wheel in `uv.lock`; HF `SWHL/RapidOCR` @ `1cfba2e9` | Apache-2.0 | measured · fallback option | WER 7.0–24.1 %, 9–17 s/doc, over-confident (≥0.95) |

Reranker/NLI/guard candidates (spec 03-A) remain Phase 3+ work; none downloaded.

## Hosted providers (official pages read 2026-12-04 by fetch; all DISABLED)
| Provider | Status | Verified facts (source) | Why |
|---|---|---|---|
| Google Gemini API | `pending_phase6` | Docs moved to aistudio.google.com/docs/{rate-limits,pricing,models,terms}. Free tier exists without billing; daily quotas reset at midnight Pacific; per-model free RPM/TPM/RPD **not published** on the docs page (shown only in the account's AI Studio page). Unpaid services: Google may use submitted content to improve products and human reviewers may read it. 18+, available regions; EEA/CH/UK client offerings require paid services. Free-tier model IDs listed include gemini-3.5-flash-lite, gemini-3.6-flash, gemini-3.8-flash (pricing page, partially read). Search grounding billed above a free monthly allowance — must stay off. | Training/human-review on free tier ⇒ only synthetic **public** data even after Phase 6; quotas unknown ⇒ conservative cap or disabled |
| Groq | `pending_phase6` | Rate-limit table (labelled base/Developer plan): e.g. `openai/gpt-oss-20b` 30 RPM, 1K RPD, 8K TPM, 200K TPD; models page shows conflicting higher numbers. Inference data not retained by default; usage metadata retained; abuse logs up to 30 days (ZDR opt-in). Free-plan card requirement and GroqCloud services agreement **not verified**. | Plan labelling ambiguous; services agreement unread |
| OpenRouter | `pending_phase6` (disabled, **not excluded**) | Re-verified 2026-12-04 on the official rate-limit/FAQ pages: `:free` model variants **20 requests/min** and **50 requests/day** with no purchase; accounts that have bought **≥ $10 credits** get 1,000/day on free models (a **paid upgrade — never used**); failed requests count toward the daily cap; a negative balance blocks even free models. The free plan is listed with "Payment options: No". Still ambiguous: terms text (updated 2026-08-31) says API calls require purchased credits — whether a zero-credit account can call `:free` models must be confirmed by a key-less docs check / user test in Phase 6. Routing controls: `provider.order`, `allow_fallbacks:false`, `data_collection:"deny"`, `zdr`. | 50 req/day fits evaluation sampling only, not the full eval set; must pin `:free` model IDs and disable fallbacks so no paid route is ever taken |
| Ollama (local) | enabled (loopback) | 0.40.19; env names verified at docs.ollama.com/faq (2026-12-04): MAX_LOADED_MODELS (CPU default 3), NUM_PARALLEL, MAX_QUEUE (default 512), KEEP_ALIVE (5m), CONTEXT_LENGTH (4096) | We set 1 model / 1 parallel / queue 8 |

All hosted providers stay disabled until Phase 6; none is permanently excluded on unverified information. Re-check all hosted facts in Phase 6 and before final delivery (terms change).


## Claim-verification NLI (Phase 7, ADR 0024)
| Model | Pin | Disk / RAM | Licence | Status | Measured |
|---|---|---|---|---|---|
| `cross-encoder/nli-deberta-v3-xsmall` (INT8 ONNX `onnx/model_quint8_avx2.onnx`) | @ `a1508764` | ~98 MB / ~0.3 GB | Apache-2.0 | **selected** (`tasks.py fetch-models --nli`) | ~1.0 s cold load, ~15 ms per pair warm; project fixtures: entailment 0.99 on correct table-row claims, contradiction 0.93–1.00 on wrong value / negation / entity swap; one measured false contradiction (range inclusion) → rule in ADR 0024 |

## Hosted providers (Phase 6, ADR 0023; order revised in P7, ADR 0025) — opt-in profile `hosted` only; default offline
| Provider | Pinned model | Free evidence (2026-12-17) | Configured limits | Status |
|---|---|---|---|---|
| Groq | `openai/gpt-oss-20b` | listed via `/models`; smoke OK; account headers 100 req/day, 8,000 tok/min; Free plan per user | 10 rpm · 80 rpd · 6k tpm · 100k tpd; **P7: `reasoning_effort: low`, 1,024 output tokens** | **P7 primary** — screen 11/12 (all eligible correct), LLM p50 0.8 s; P6 failures = reasoning tokens exhausting 512 (ADR 0025) |
| Gemini | `gemini-3.1-flash-lite` | listed; smoke OK; free-tier project per user (billing not API-verifiable); free tier may use inputs → synthetic/public only | 5 rpm · 50 rpd · 100k tpm · 200k tpd; **P7: `thinkingLevel: low`, 1,024 tokens** | **P7 secondary** — screen 11/12, LLM p50 2.2 s, max 12.5 s; earlier "invalid output" = our parser rejecting `refusal_reason: null` + truncation |
| OpenRouter | `nvidia/nemotron-3.5-lightning:free` | listed with $0 prompt/completion pricing; account `is_free_tier: true`, no credits; `allow_fallbacks=false` | 10 rpm · 40 rpd | **P7: disabled** — no `response_format` support; empty content (finish=length) at 512 and 2,048 tokens |
| — | `gemini-2.5-flash-lite` | HTTP 404 for this key | — | rejected |
| OpenRouter | `google/gemma-4-31b-it:free` | P7 re-verified $0/$0, `response_format` supported; allowlisted | same as OpenRouter | **P7 challenger: not selected** — 1 correct answer (19 s), then upstream HTTP 429 |
Evidence: `docs/experiments/p6_providers/verification.json` (model ids, pricing fields, call log; no keys).


### Quota readiness for Phase 7 (2026-12-17, 20:30 IST; no requests spent to prepare this)
Labels: **[P]** provider-reported (response headers/API), **[D]** provider documentation (not
re-verified live), **[A]** application-tracked (`provider_usage`, UTC day).
| | Groq `openai/gpt-oss-20b` | Gemini `gemini-3.1-flash-lite` | OpenRouter `nvidia/nemotron-3.5-lightning:free` |
|---|---|---|---|
| Free-tier limits | [P] 100 requests/day, 8,000 tokens/min (headers; requests replenish continuously: reset 14m24s after one call) | not exposed by the API; [D] per-model free limits are listed in AI Studio, reset at midnight Pacific (13:30 IST) | [P] account `is_free_tier: true`, key limit 100, usage 0; [D] free models ~20 req/min and a small daily cap for accounts without purchased credits |
| Used today before closing [A] | 4 requests (2 failed, cause not captured), 2,287 tokens | 2 requests, 2,618 tokens | 0 |
| Used outside app tracking [P] | 1 smoke (86 tokens) + 1 model list | 2 smokes (1 HTTP 404 on another model) + 1 list | 2 smokes (1 upstream 429 on another model) + model list + key info |
| Closing pass [A] | 2 requests, 2,840 tokens (both OK) | 0 | 0 |
| Configured app limits | 10 rpm · 80 rpd · 6,000 tpm · 100k tpd | 5 rpm · 50 rpd · 100k tpm · 200k tpd | 10 rpm · 40 rpd |
| Estimated remaining today | ~92 [P-derived] / 72 under app limit | 48 under app limit (provider figure unknown) | 38 under app limit |
| Reliability seen | 2/4 live answer calls errored (fell back) | 2/2 answer calls OK, 2.7 s smoke | 1 smoke OK (content null on 8 tokens) |
| Phase 7 capacity (per day, app limits) | ≈ 75 answers, but ≤ 2–3 per minute (tpm) | ≈ 48 answers, 5/min | ≈ 38 answers |
Uncertainties: Gemini/Groq billing state is not API-readable (user-confirmed free plans);
Gemini free limits per model must be read in AI Studio; app counts use UTC days, providers may
reset differently (Gemini Pacific midnight, Groq rolling); unused quota does not accumulate.

## Phase 7A local challenger (2026-12-18; same code, same 10 dev cases, local only)
Cases G5-R004 R020 R061 R079 R017 D007 R074 D028 R036 R048: numeric, multi-source, refusal,
restricted, mixed and historical. Both arms re-verified with the final 7A verifier (`__replay`).
The RAM sampler now counts `llama-server.exe` (Ollama's model runner).

| Model | Correct | Wall p50 / p95 | Runner RSS (Ollama tree) | Min available RAM | Structured-output failures | Admission failures / unavailable |
|---|---|---|---|---|---|---|
| `qwen2.5:3b-instruct` (baseline) | **10/10** | **44.6 / 62.2 s** | **2.59 GB** | 3.58 GB | 0 | 0 / 0 |
| `qwen3:4b` Q4_K_M, `think: false`, est_ram 4.2 GB | 9/10 (answered unanswerable D007) | 60.9 / 79.9 s | 4.64 GB | 2.38 GB | 0 | 0 / 0 |

Citation adherence: value-support accuracy 7/7 for both arms. Quotes verified: 9/9 (3B) and 10/11 (4B).

**Decision: retain `qwen2.5:3b-instruct`.** On this subset the 4B is not better and is about
37 % slower, with about 2 GB more resident memory. The 3B's research-only licence remains a
documented limitation of this non-commercial prototype; the Apache-2.0 4B is the known swap
(`generation.model: qwen3:4b`, `generation.think: false`, `est_ram_gb: 4.2`). The 4B model
stays installed (2.5 GB); remove it with `ollama rm qwen3:4b` if disk space matters.
Limitation: n = 10, so this does not rule out a 4B gain on harder cases.

## Phase 11B (2026-12-18) — final configuration, no model changes
Models and providers unchanged (qwen2.5:3b-instruct local; Groq `openai/gpt-oss-20b` → Gemini `gemini-3.1-flash-lite`;
OpenRouter disabled; BGE-small, bge-reranker-v2-m3 INT8, nli-deberta-v3-xsmall). 11B usage: Groq 6 requests,
Gemini 21 (configured caps enforced atomically; no billing). Provider free terms were **not re-fetched** in 11B
(last verified P6/P7, 17 Dec); re-check the provider pages before any public demonstration.
Measured 11B: hosted p50 3.4 s / p95 8.9 s (n = 27); local p50 30.8 s (n = 5), first answer after start 46–56 s.
