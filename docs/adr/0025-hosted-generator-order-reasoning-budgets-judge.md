# ADR 0025 — Hosted generator order, reasoning budgets and the independent judge (Phase 7)

Status: accepted (Phase 7, 2026-12-17). Evidence: `docs/experiments/p7/screen*_*.json`,
`docs/experiments/p7/README.md`. Supersedes the provisional order in ADR 0023.

## Context
Phase 6 enabled three free hosted providers in a provisional order; Groq failed 2/4 live answer
calls. Phase 7 screened the candidates on one common dev subset (12 cases: numeric, policy
condition, multi-part, version change, future version, three multi-hop, two unsupported, one
public-reference compare), every case through the real `AnswerService`, with **local fallback
disabled** (`generation.local_fallback: false`) so a hosted failure is recorded as
"unavailable" instead of being silently answered by the local model.

## Findings (root causes, measured)
| Candidate | Result on 12 | Failure cause found |
|---|---|---|
| Groq `openai/gpt-oss-20b` | 11/12 (all 11 eligible correct), LLM p50 0.8 s, max 1.2 s | P6 failures: reasoning model; hidden reasoning shares `max_tokens` (512) → empty/truncated content. Fixed with `reasoning_effort: low`, `include_reasoning: false`, 1,024-token budget (reproduction in the P7 report) |
| Gemini `gemini-3.1-flash-lite` | 11/12 (all 11 eligible correct), LLM p50 2.2 s, max 12.5 s | (a) returned `"refusal_reason": null` → our strict parser rejected a correct answer; (b) thinking tokens truncated JSON at 512. Fixed: tolerant envelope (null → "", code fences), `thinkingLevel: low`, 1,024 tokens |
| OpenRouter `nvidia/nemotron-3.5-lightning:free` | 0 answers | model does not support `response_format`; spent 2,048 tokens reasoning, empty content (finish=length), 90 s |
| OpenRouter `google/gemma-4-31b-it:free` (the one challenger; $0/$0 re-verified) | 1 correct (19 s), then HTTP 429 upstream → circuit open | shared free pool rate-limited |
The 12th case (G5-R057) stayed local by policy: the payload scan flags an "account" pattern in a
public CISA document (a guardrail false-positive candidate, Phase 8). A second defect found by
the screen: any PUBLIC non-synthetic document in the context made the whole request ineligible;
fixed (`answer_service.egress_approved`: PUBLIC or approved synthetic), confidential/restricted
still refused by classification (tests in `test_claim_checks_p7.py`, security suite unchanged).

## Decision
- Production hosted order: **Groq gpt-oss-20b → Gemini 3.1-flash-lite → local Ollama**.
  OpenRouter disabled in the hosted profile (kept allowlisted, `:free` only, for future checks).
- Per-provider `reasoning_effort` and `max_output_tokens` in config (validated); quota estimates
  use the provider's own output budget.
- Provider errors now carry the HTTP status and the provider's machine-readable error code/type
  (never the message, which may echo payload, never headers); empty content is an error.
- **Judge**: a different model family from the generator — Gemini judges Groq/OpenAI-family
  answers, Groq judges Gemini answers; local (protected) answers are never sent to a hosted
  judge: deterministic scores + human review only. Batched 5 cases per call, structured verdicts.

## Alternatives / not done
- Groq `openai/gpt-oss-120b`, `qwen/qwen3.8-27b`: not screened — the 20b model already answered
  every eligible screening case correctly; a larger challenger had no failure to fix (V4.1 §5).
- Keeping OpenRouter as a last hosted fallback: rejected for now; a failing third hop adds
  10–90 s before the local fallback with no measured success.

## Consequences
- Hosted quota tonight: Groq app cap 80/day (account header 100/day, rolling), Gemini cap 50/day;
  experiments are sized so the frozen held-out run and judging fit (P7 report, quota table).
- The selected models are small/fast; quality differences between Groq and Gemini on the screen
  are not separable (both 11/12). Gemini is slower and more variable.
