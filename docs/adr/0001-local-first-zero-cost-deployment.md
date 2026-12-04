# ADR 0001 — Local-first, zero-cost runtime; deployment decision deferred
Status: accepted (Phase 0) · Date: 2026-12-04 · Phase: 0

## Context
The prototype must run with zero incremental spend on a CPU-only Windows laptop (16 GB, measured
~4–6 GB free with normal apps open). Synthetic data is still treated as sensitive. The reviewer may
or may not require a public URL (**unknown — asked at Phase 0 gate**).

## Alternatives
1. **Local-first (selected):** all storage/retrieval/guards local; local LLM via Ollama; hosted
   free tiers optional *after* Phase 6, only for public/approved data. + no cost, works offline,
   strongest privacy. − slower generation on CPU; RAM pressure.
2. Hosted-first (free Gemini/Groq as primary): + fast answers. − free tiers change, have quotas,
   and Gemini's free tier may use inputs to improve products (human review) → confidential data
   could never go there anyway; demo breaks offline/at quota.
3. Cloud deployment (Vercel + free backend): − no verified free backend with enough RAM for local
   models; would split architecture before core works.

## Decision
Option 1. Offline is the installation default and is enforced in code (`EgressPolicy`, config
validator rejects hosted mode before the Phase 6 gate). Cloud is not set up; `DEPLOYMENT_DECISION.md`
tracks the open URL question.

## Update 2026-12-04
User decision: build a fully functional local application first, keep the architecture cloud-compatible, and defer the public-URL decision until the core is complete.

## Consequences
CPU latency must be measured and reported honestly; one heavy model at a time (ADR 0005).
Hosted speed-ups only for eligible data and after the security gate.

## How to change / retest
Flip `security_gate.hosted_approved` only via a Phase 6 ADR + leak suite pass; rerun
`tests/security` and latency/quality evaluation per provider.

## Plain language
The assistant runs entirely on the laptop, like an offline app. Sending data to a cloud AI is
treated as "leaving the building": blocked unless the data is public and the security review passed.
