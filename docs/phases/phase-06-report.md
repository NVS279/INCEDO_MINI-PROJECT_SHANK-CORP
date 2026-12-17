# Phase 6 report — Authentication, department governance, hosted egress gate

**Run type:** conditional autonomous run authorised by the user (2026-12-17, user away ~15:40–20:00
IST). The Phase 5 gate was self-assessed APPROVED WITH DEFERRALS (phase-05-report.md), which
triggered this phase. This is user-authorised conditional advancement, **not an external review**.
**Time (by `date`):** ≈16:05–16:50 IST, plus a usage-limit pause of unknown length → ≈0.8 h of
wall-clock work recorded (V4.1 budget 3 h). Labels: [I] implemented, [M] measured, [U] unmeasured.

## 1. Authentication and sessions [I][M] — ADR 0022
- Argon2id password hashes only, with equal-time failure for unknown IDs and one generic message.
- Server-side sessions store only SHA-256(token):
  - idle timeout 30 min, absolute lifetime 8 h;
  - logout, logout everywhere, admin revocation and account disable all end sessions;
  - a fresh token is issued on every login (no fixation).
- Throttling: 5 failures per account and 20 per address, then a 15-min lockout (HTTP 429).
- Cookie: httpOnly, SameSite=Strict, Path=/api. A non-loopback bind is refused unless the cookie
  is Secure.
- CSRF: custom header plus Origin check (existing) together with SameSite=Strict.
- Dev personas are off by default (404). They remain available only for automated test suites.
- The client cannot choose a role, department or grade: extra login fields are ignored and
  identity is re-resolved from the directory on every request.
- Admin separation:
  - `system_admin` can revoke sessions and disable accounts;
  - `security_auditor` reads audit metadata only;
  - neither can approve or read content.
- Demo accounts (12 synthetic personas): `python scripts/tasks.py accounts seed-demo` writes
  random passwords ONLY to the git-ignored `var/secrets/demo_credentials.local.txt`.

## 2. Document governance [I][M] — ADR 0022
- Flow: upload → in_review → per-scope approval (never the uploader) → publish → atomic reindex.
  Also supported: reject, quarantine with cross-department release/block, retire, ACL narrowing,
  and version replacement. Every step is audited.
- Owner rules: declared owner must equal the uploader's department, which must equal the
  `authority.yaml` taxonomy owner. Co-owners come from the taxonomy; the ACL comes from a preset.
- Advisory classifier, benign false-mismatch rate (each costs one extra review, never a leak):
  - dev half: 6.4%;
  - **held-out half: 7.5% (6/80)**.
  - Synthetic disguised Services→Finance upload: quarantined; the Finance reviewer sees no text.
- Sensitive content (PAN, salary, account numbers) under an internal label is quarantined.
- Joint HR+Finance documents need both heads; admins cannot approve.
- **Index consistency:**
  - after publish and retire, the active index chunk count equals the published chunk count
    (tests, and live: back to revision `8b119cdc8c7f`, 2,009 = 2,009);
  - vectors are reused by embedding key (the first build after the change re-embeds once; live
    publish reindex took 10.5 s with the embedding cache).

## 3. Hosted providers and zero cost [I][M] — ADR 0023
- The default stays **offline**. `SHANK_PROFILE=hosted` opts in. Order: groq → gemini →
  openrouter → local Ollama.
- Enabled model IDs, verified live:
  - Groq `openai/gpt-oss-20b`;
  - Gemini `gemini-3.1-flash-lite`;
  - OpenRouter `nvidia/nemotron-3.5-lightning:free` ($0 pricing, account `is_free_tier: true`,
    no credits).
- Rejected live: `gemini-2.5-flash-lite` (404), `google/gemma-4-31b-it:free` (upstream 429).
- Free status of the Gemini and Groq projects relies on the user's statement plus provider
  docs; billing state is not readable via API (runbook: disable if billing is ever linked).
- **Live hosted calls this phase: 15**:
  - 4 listing/key-info calls (no content);
  - 5 smoke calls (fixed synthetic prompt);
  - 6 answer calls in the live app test (Groq 4, of which 2 errored and fell back; Gemini 2).
  - Groq daily use 4/80 configured (4/100 account). No warnings, no 429s.
- Controls:
  - model allowlist, config refuses an enabled hosted provider without limits;
  - persisted per-minute/day quota with 80% audit warning;
  - circuit breaker (429 opens immediately); one bounded retry;
  - `:free`-only OpenRouter with `allow_fallbacks=false`.

## 4. Egress security [M]
- Mock transports capture every byte: 18 tests.
  - Offline mode sends nothing.
  - CONFIDENTIAL, RESTRICTED and UNKNOWN never leave.
  - INTERNAL needs both item approval (synthetic) and the config opt-in.
  - The payload scan blocks PAN, Aadhaar, e-mail, phone, keys, canaries and employee IDs.
  - Keys never appear in bodies, URLs or errors; a request without an egress ticket is refused.
- Through the real `AnswerService` over all personas:
  - hosted bytes only when the egress invariant holds; canary and PAN absent from captured bytes;
  - both the hosted and the local path were exercised;
  - SQL answers never call a model.
- **Observed leaks: 0** (deterministic suites and live run).

## 5. Verification levels (standing rule)
| Level | Result |
|---|---|
| Component | credentials, sessions, throttle, classifier, quota/circuit, adapters, payload scan (unit + security suites) |
| Integration | `test_auth_real.py` 9, `test_governance.py` 6 (isolated workspace), `test_hosted_egress.py` 18; full `tasks.py check` **469 passed, coverage 83 %**; UI 16 tests + build |
| Live application | real API (hosted profile) + Ollama, real login: **23/23 checks passed** (`docs/experiments/p6_providers/live_app_checks.json`) |

Live checks covered:
- unauthenticated 401; dev login 404; generic wrong-password message; lockout 429;
- cookie flags; employee blocked from admin endpoints;
- SQL authorised (19,29,584.50) and denied (no values);
- eligible hosted answer (Gemini served after a Groq error); restricted question kept local
  (RAM admission refused locally; nothing sent out);
- own citation 200, other user's citation 404;
- wrong-department upload 403; self-approval and admin approval 403;
- head approves → published → retrieved and cited; retire → no longer cited;
- auditor sees route metadata; admin revokes sessions; logout ends the session.

## 6. Defects found and fixed during the phase
1. The "why" panel showed the configured local model even when a hosted model answered. It now
   shows the provider and model that served.
2. OpenRouter reasoning models return `content: null`, which was parsed as "None". It is now an
   empty string.
3. A hosted error reason was opaque (`groq:error`); the HTTP status is now included.
4. My vector-reuse design first trusted the catalog for old vectors (unsound). It was replaced by
   embedding-key matching before any test ran.
5. Old Phase 0/1 config tests encoded `pending_phase6`; they were updated deliberately, with
   assertions kept or strengthened.

## 7. Remaining limitations (non-blocking; owners)
- Groq `gpt-oss-20b` errored on 2 of 4 answer calls (cause not captured in that run; the status is
  now recorded). Fallback worked → **P7** generator screening decides the hosted order and model.
- Real-model mixed-answer correctness and RAM pressure: the local model is often refused with
  other apps open → **P7/P9**.
- No MFA, no self-service password reset; address throttling is coarse → documented (local
  prototype).
- Classifier is keyword-based (7.5% benign false mismatch) → **P8** adversarial review.
- Quota day = UTC (Gemini resets at Pacific midnight); limits keep a margin.
- Session-expiry timing was verified with a fake clock (integration), not by waiting 30 min live.

## 8. Gate self-assessment
- Employee: real login works; the answer, citation and SQL experience is unchanged.
- Department manager: upload, review and approve works end to end; nothing is published before
  approval.
- Administrator: operational powers only; no content or approval powers.
- Security and privacy: 0 access or egress leaks across deterministic and live checks; offline
  default; keys env-only.
- Business functionality: P5 routing and SQL intact (full suite).
- Evaluation integrity: no held-out data used; classifier tuned on the dev half only; mocked
  results are labelled separately from live ones.
- Runtime reliability: provider failure fell back live.
- Zero cost: 15 live calls, all free models, quotas enforced.

**Status: GATE REACHED — self-assessed APPROVED WITH DEFERRALS** (§7). Stopping here. Phase 7
needs the user's explicit approval.
