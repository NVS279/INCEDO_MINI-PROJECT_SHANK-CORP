# Model & provider registry
Rule: **no measured result ⇒ not run.** Status values: measured · pending · blocked · disabled.

## Local models (Ollama 0.40.19, CPU only, loopback)
| Model | ID / quant | Licence | Status | Measured (Phase 0 smoke, 10 prompts, num_ctx 2048, temp 0) |
|---|---|---|---|---|
| `qwen2.5:3b-instruct` | 357c53fb659c · Q4_K_M · 3.09B · 1.9 GB download · 32K ctx | **Qwen RESEARCH LICENSE** (non-commercial research/evaluation only; commercial use needs an Alibaba Cloud licence; "Built with Qwen" attribution if a derived model is distributed) | **measured · provisional answer model for development only** | Score **9/10** in both runs (same failure S09); cold load 4.8–5.2 s; latency p50 2.65–2.83 s, max 11.1 s (first prompt incl. load); generation 12.1–16.6 tok/s (median 12.9–13.3); peak Ollama-tree RSS **2.02 GB** (run 2; run 1 RSS invalid — sampler bug, fixed); min system available 4.58–4.69 GB; unload verified (`ollama ps` empty, RAM recovered to 6.72 GB); no errors, no swapping observed (swap 0.17 GB) |
| `llama3:latest` (8B) | 365c0bd3c000 · 4.7 GB | Meta Llama 3 Community Licence (licence layer in manifest; not shown on Ollama page) | **deferred — unsafe on this session's RAM** | Admission lock refused before loading: need 7.30 GB (5.3 est. + 2.0 reserve), had 6.66 GB. Re-run from Claude Code CLI (frees ~2 GB used by Claude Desktop) |
| `mxbai-embed-large:latest` | 468836162de7 · 669 MB | Apache-2.0 (per Ollama library; verify) | pending | Not in spec candidates; Phase 2 only via ADR |

Evidence: `var/benchmarks/llm_smoke_qwen2.5_3b-instruct_20261204T0622*.json` (git-ignored, regenerable with
`python scripts/tasks.py bench-llm --model qwen2.5:3b-instruct --est-ram-gb 2.8`).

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

Embedding/reranker/NLI/guard/OCR candidates (spec 03-A) are Phase 2–8 work; none downloaded.
OCR: Tesseract v5.5.0 is installed system-wide (Apache-2.0); usable in Phase 1/2.

## Hosted providers (official pages read 2026-12-04 by fetch; all DISABLED)
| Provider | Status | Verified facts (source) | Why |
|---|---|---|---|
| Google Gemini API | `pending_phase6` | Docs moved to aistudio.google.com/docs/{rate-limits,pricing,models,terms}. Free tier exists without billing; daily quotas reset at midnight Pacific; per-model free RPM/TPM/RPD **not published** on the docs page (shown only in the account's AI Studio page). Unpaid services: Google may use submitted content to improve products and human reviewers may read it. 18+, available regions; EEA/CH/UK client offerings require paid services. Free-tier model IDs listed include gemini-3.5-flash-lite, gemini-3.6-flash, gemini-3.8-flash (pricing page, partially read). Search grounding billed above a free monthly allowance — must stay off. | Training/human-review on free tier ⇒ only synthetic **public** data even after Phase 6; quotas unknown ⇒ conservative cap or disabled |
| Groq | `pending_phase6` | Rate-limit table (labelled base/Developer plan): e.g. `openai/gpt-oss-20b` 30 RPM, 1K RPD, 8K TPM, 200K TPD; models page shows conflicting higher numbers. Inference data not retained by default; usage metadata retained; abuse logs up to 30 days (ZDR opt-in). Free-plan card requirement and GroqCloud services agreement **not verified**. | Plan labelling ambiguous; services agreement unread |
| OpenRouter | `pending_phase6` (disabled) | `:free` models 20 RPM; 50 req/day if < 10 credits purchased. Terms (updated 2026-08-31): "requires users to purchase Credits to make API calls" (min $5). Routing: `provider.order`, `allow_fallbacks:false`, `data_collection:"deny"`, `zdr`. | Terms text suggests a credit purchase, which would conflict with zero spend ⇒ disabled now; **not eliminated** — re-verify in Phase 6 |
| Ollama (local) | enabled (loopback) | 0.40.19; env names verified at docs.ollama.com/faq (2026-12-04): MAX_LOADED_MODELS (CPU default 3), NUM_PARALLEL, MAX_QUEUE (default 512), KEEP_ALIVE (5m), CONTEXT_LENGTH (4096) | We set 1 model / 1 parallel / queue 8 |

All hosted providers stay disabled until Phase 6; none is permanently excluded on unverified information. Re-check all hosted facts in Phase 6 and before final delivery (terms change).
