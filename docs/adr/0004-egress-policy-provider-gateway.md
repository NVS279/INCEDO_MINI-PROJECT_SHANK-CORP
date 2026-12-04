# ADR 0004 — Central egress policy and provider gateway contract
Status: accepted (contract + tests Phase 0; hosted adapters only after Phase 6 gate)

## Context
Multiple future call sites (generation, rewrite, judge, guards, telemetry, retries, fallbacks) could
send data out. Free-tier terms (verified 2026-12-04, see MODEL_REGISTRY) differ: Gemini free tier may
use content to improve products; OpenRouter terms state credits must be purchased; Groq plan labels
are ambiguous.

## Alternatives
1. **One deterministic `EgressPolicy` + `GuardedTransport` that refuses ticketless requests (selected).**
2. Per-adapter checks — easy to forget one path (e.g. a retry or a judge call).
3. Redact-then-send for confidential data — redaction misses things; spec forbids downgrade by masking.

## Decision
Ordered rules (loopback allow → offline deny → gate → registered/enabled/eligible provider →
classification ≤ PUBLIC, or INTERNAL with item approval + config → PII/secret scan passed).
`UNKNOWN` is strongest; unlabelled messages default to UNKNOWN. `ProviderGateway` evaluates the
policy before every attempt including fallbacks and records `fallback_from`. Tests use a mock
transport and a canary string to prove restricted bytes never reach the transport; the whole test
suite blocks non-loopback sockets.

## Consequences
All hosted providers `pending_phase6` (disabled, none permanently excluded; OpenRouter terms suggest a credit purchase — re-verify). Hosted mode fails config validation until
the gate. Quotas/circuit breakers come in Phase 6/9.

## Plain language
There is one security guard at the only exit door. Every outgoing message must show a ticket
saying what's inside; secret things are never let out, and in offline mode nothing goes out at all.
