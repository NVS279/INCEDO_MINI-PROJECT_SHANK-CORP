# ADR 0023 — Free hosted providers behind the egress gate, with quotas and local fallback (Phase 6)

Status: accepted (Phase 6, 2026-12-17). Production default remains OFFLINE. Hosted generation is
an explicit opt-in profile (`SHANK_PROFILE=hosted`).

## Decision
- **Adapters** (`generation/hosted_clients.py`): Groq and OpenRouter (OpenAI-compatible) and
  Gemini (`generateContent`, key in the `x-goog-api-key` header, never in the URL).
  - All go through `GuardedTransport`: a request without an egress ticket is refused, and the
    policy is re-checked on the wire.
  - Keys are `SecretStr` read from the environment/.env by the settings loader; they appear only
    in the auth header and never in errors, logs or reports.
- **Routing** (`generation/routed_llm.py`), in order groq → gemini → openrouter → local Ollama.
  Each hosted candidate passes, before any byte is sent: egress policy → circuit breaker →
  free-tier quota. A failure falls back to the next provider; content is never fetched twice.
  Local generation runs inside the RAM admission lock.
- **What may leave:**
  - the typed question is treated as at least INTERNAL;
  - PUBLIC evidence, or INTERNAL evidence that is synthetic (item approval) with the
    `egress.allow_internal_with_approval` opt-in;
  - a payload scan must pass: PAN, Aadhaar, account, card, e-mail, phone, API keys, canaries
    and employee IDs all block egress;
  - CONFIDENTIAL, RESTRICTED and UNKNOWN never leave. SQL results never reach any model (the SQL
    route is deterministic), and query rewriting, verification and judging are local code.
- **Zero cost:**
  - per-provider `models_allowed` and conservative `rpm`/`rpd`/`tpm`/`tpd` set below the free
    limits; config validation refuses to enable a hosted provider without them;
  - OpenRouter accepts only `:free` ids, sends `provider.allow_fallbacks=false`, and the account
    reports `is_free_tier: true` with no credits;
  - quota is persisted per minute and per UTC day, with an 80% audit warning; 429 opens the
    circuit immediately; one bounded retry only when Retry-After is 5 s or less.

## Verified (live, minimal calls; `docs/experiments/p6_providers/verification.json`)
| Provider | Model (pinned) | Evidence | Limits configured |
|---|---|---|---|
| Groq | `openai/gpt-oss-20b` | listed; smoke OK; account headers: 100 req/day, 8,000 tok/min | 10 rpm, 80 rpd, 6,000 tpm, 100k tpd |
| Gemini | `gemini-3.1-flash-lite` | listed; smoke OK ("OK") | 5 rpm, 50 rpd |
| OpenRouter | `nvidia/nemotron-3.5-lightning:free` | listed with $0 prompt/completion pricing; smoke OK; `is_free_tier: true` | 10 rpm, 40 rpd |

- Rejected after live checks:
  - `gemini-2.5-flash-lite`: HTTP 404 for this key;
  - `google/gemma-4-31b-it:free`: upstream 429.
- Phase 7 chooses between candidates on quality; Phase 6 did no model comparison.
- **Free status of the Gemini and Groq projects rests on the user's statement** ("free-tier
  project", "Free plan") plus the providers' documentation; billing state cannot be read through
  their APIs. If a billing account is ever linked, the Gemini provider must be disabled (runbook).
- Gemini's free tier may use inputs to improve products, which is why only synthetic,
  public or approved-internal data is eligible.

## Alternatives rejected
- An LLM classifier for egress (non-deterministic and itself egress).
- Hosted judges in Phase 6 (deferred to Phase 7, same gate).
- Paid fallbacks (forbidden).
