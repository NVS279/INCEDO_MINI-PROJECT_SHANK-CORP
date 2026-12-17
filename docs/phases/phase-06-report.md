# Phase 6 report — Authentication, department governance, hosted egress gate

**Run type:** conditional autonomous run authorised by the user (2026-12-17, user away ~15:40–20:00
IST). The Phase 5 gate was self-assessed APPROVED WITH DEFERRALS (phase-05-report.md), which
triggered this phase. This is user-authorised conditional advancement, **not an external review**.
**Time (corrected from commit/file timestamps):** first pass 15:55–16:43 IST (≈0.8 h wall clock;
an assistant usage-limit interruption of unknown length fell inside the session, so active time
is ≤ 0.8 h; the earlier "16:05–16:50" was an estimate). Closing pass: see § Closing pass. Labels: [I] implemented, [M] measured, [U] unmeasured.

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


## Closing pass (user-approved, 2026-12-17 from 20:06 IST)
Scope fixed by the user: no Phase 5 experiments, no held-out data, no model comparison; temporary
app-enforced hosted caps (groq +5, gemini +5, openrouter +2 requests, retries and failures
included) via `configs/profiles/hosted_p6close.yaml` (removed after the gate).

### Defects found and fixed
1. **Why panel mislabelled every model "(local)"** (frontend hard-coded label). Now the server
   reports `execution` (hosted/local), the model that actually served
   (`provider:model`), skipped providers with reasons (`fallback`) and `verification` status.
2. **Retries were counted as one request** and failed calls charged 0 tokens. Now every attempt
   is counted, failed calls are charged the estimate, and admission reserves room for a retry.
   Estimated tokens = input chars/3 + the full output allowance (was chars/4).
3. **No UI for retire / access narrowing.** Added "Published documents you manage" (owner
   head/delegate only; same server rule as the actions; confirmation dialogs; status messages).
4. Historical-answer protection already existed (P4): every stored answer's document sources and
   SQL grants are re-authorized on every read; the whole answer is hidden otherwise. Added
   governance-path regression tests (retire, ACL narrowing incl. follow-up context, citation and
   page 404, conversation list).

### Phase 5 live integration (authenticated API, real local model qwen2.5:3b, 19 dev questions)
| Group | Result |
|---|---|
| Documents: current, ordinary, 2 historical (G5-R015/R004/R021/R006) | 4/4 correct values with valid citations (30 days; INR 500; INR 3,500 for 1 Jun 2025; 45 days in FY2025-26) |
| SQL count, count, average, sum, weighted sum, ranking | 6/6 answered with table citations (141 BLR; 28; 96.65 %; INR 48,96,000; INR 1,54,05,000; HYD 238). Values match P5 reference SQL where a reference exists; ranking has no frozen reference |
| Mixed, real model (G5-D032 local; G5-D029 local) | 2/2 complete: SQL figure + document policy, both cited (11 sick records + 10 days/year; 28 client-months + Gold 1 hour). Structural completeness only, not a semantic score |
| Unanswerable (G5-D002, G5-R014) | 2/2 refused, no citations |
| Authorization denial: SQL (G5-D027), document (G5-R034) | 2/2 refused, no figures, no leak |
| Cross-path mixed (employee: HR payroll + payslip release) | SQL part denied with the generic note; document part answered from an all-employee document (DOC-136). Correct; nothing restricted disclosed |
| Local restricted/confidential | R2 confidential multi-source (DOC-052 + DOC-063) answered; R3 restricted (DOC-175, 18 %) answered; R1 restricted (DOC-124) **refused at verification** (generated claims not supported → P7 quality, not a security failure). All three ran on `ollama:qwen2.5:3b-instruct`, execution local, no hosted provider contacted |

- RAM: 7.35 GB free before the first local question (user closed apps); 4.4–6.2 GB during the
  run. Admission was enforced, never bypassed. Latency 35–122 s per local answer (cold load
  included; P9).
- Egress: G5-D029 for the operations L3 retrieved confidential evidence, so all three hosted
  providers were skipped by egress (`groq:egress, gemini:egress, openrouter:egress`). **0 hosted
  requests** were spent on it.

### Browser walkthrough (built-in browser, real sign-in) — 18/18 [M]
Evidence: `docs/experiments/p6_closing/browser_walkthrough.json`. Two test-harness steps are
disclosed there: a synthetic file was attached to the upload input by script, and native
confirmation dialogs were auto-accepted (their texts were captured).
- **Employee:** wrong password gives the generic error; sign-in works; history is listed; the
  earlier Zephyrine answer is Hidden (its source was retired).
  - Mixed hosted answer: London 24 employees [D1] + 25 days of leave [1]. Why panel:
    `groq:openai/gpt-oss-20b (hosted, free tier)`, verification answered.
  - The citation opens the viewer with the verified quote (DOC-137 v1).
  - Out-of-scope payroll question: denied, no figures.
  - Document question (hosted): INR 84.00 per USD [1].
- **Session revocation:** the system admin revoked the employee's sessions through the API while
  the browser was signed in; the browser returned to sign-in.
- **Department L3 (uploader):**
  - no manage section;
  - wrong-department type refused, nothing stored;
  - valid upload `UPL-EA3740E65B` in review;
  - the uploader's queue is empty (no self-approval).
- **Department head:**
  - approval from the queue preview → published (reindex);
  - question → cited, served by `ollama:qwen2.5:3b-instruct (local)`, with "Fallback: skipped
    groq:egress, gemini:egress, openrouter:egress" (confidential);
  - Remove access `dept_head:operations` (confirm) → the head's own earlier answer immediately
    Hidden;
  - Retire (confirm) → retired.
- **System admin:** no manage section, nothing to review; direct API retire 403, audit 403.
- **Security auditor:** audit metadata only, including the admin's denied attempt; retire and
  revoke-sessions 403. There is no audit screen in the UI (API only; a dashboard is not a P6 surface).
- **Logout:** 204, then `/api/me` 401.

### Permission revocation surfaces
| Surface | Result |
|---|---|
| Dense + sparse retrieval | revoked or retired documents are not cited (live and tests); every hit is re-checked against the catalog, and the index is rebuilt |
| SQL access | grants re-resolved per request; revoked dataset grants hide stored SQL answers (P5 test) |
| Citation resolution, page images | 404 after revocation (tests, live) |
| Conversation history, previews, follow-ups | whole answer hidden (live browser + tests); previews are the user's own question; follow-up context uses only the user's own questions |
| Cached answers/evidence | **N/A**: no answer or evidence cache exists (reranker and embedding caches hold model weights or vectors keyed by text, never served to users) |
| Document downloads | **N/A** beyond page images (no download endpoint) |
| Existing sessions | identity and ACL resolved on every request; admin session revocation verified live |
| Dashboard / audit visibility | auditor-only metadata API; no dashboard surface exists (N/A) |
Content already shown to a user cannot be recalled; the system only stops serving it.

### Hosted usage, closing pass (application-tracked, provider-confirmed by successful responses)
Groq 2 requests, 2,840 tokens (both successful). Gemini 0. OpenRouter 0. Caps not reached; no
warnings. Phase 6 total: 9 metadata/smoke calls + 8 answer calls = 17 live hosted calls.

## Closing gate assessment (closing pass, 2026-12-17)
| Perspective | Assessment |
|---|---|
| Employee | sign-in, answers with citations and viewer, honest refusals, hidden history after revocation: verified in the browser |
| Department manager | upload → review → publish → retrieve → narrow → retire, all in the UI; no self-approval; wrong-department refused |
| Business analyst | count, sum, average, weighted sum and ranking correct live; mixed answers keep both parts; denied data parts are named without figures |
| Administrator | session revocation works; no content, approval or audit access |
| Security and privacy | 0 leaks across browser, live API, integration and mocked-transport tests; restricted and confidential data ran locally; SQL never sent to a model; offline default; credentials never logged |
| Evaluation specialist | dev questions only; mocked vs live labelled; structural completeness is not reported as semantic correctness; parser vs end-to-end SQL kept apart |
| Software engineer | 471 tests + 16 UI tests, coverage 83 %; temporary caps removed; index consistent (2,009 = 2,009) |

**Implemented and measured live:** all items above. **Simulated (mocked transport / fake clock):**
quota exhaustion, provider failure chains, session expiry timing. **Unverified:** Gemini and
OpenRouter answering inside the app in the closing pass (not needed: Groq served; both answered
live in the first pass), and semantic answer quality (Phase 7).

**Recommended status: APPROVED WITH DEFERRALS.** Deferrals: local answer quality and latency (P7/P9);
Groq reliability observation; no MFA (prototype); keyword classifier precision (P8). No
authorization, leakage or integration defect is open.
