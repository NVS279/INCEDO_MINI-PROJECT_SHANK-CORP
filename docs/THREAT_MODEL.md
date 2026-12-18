# Threat model (Phase 1 update; hardened in P6, attacked in P8)
STRIDE + LLM-specific. "Test" = where it is (or will be) verified. Residual risk stated honestly.

| ID | Threat | Mitigation (design) | Test / phase | Residual risk |
|---|---|---|---|---|
| TH01 | **Wrong-owner upload** (Services head publishes Finance doc) | Authoritative owner/action scope check before intake; generic error; no raw bytes retained | **P1: `test_wrong_owner_rejected_before_intake`** (audited, nothing stored), P6 matrix | Misconfigured grants |
| TH02 | Disguised mismatch (declares Ops, content is Finance) | Classifier mismatch → reject/quarantine; minimal review request to Finance; no metadata leak | P6 labelled cases | Classifier false negatives → still never auto-publish |
| TH03 | Forged department/ACL/egress metadata from client | Server ignores client values without policy validation | P1/P6 | — |
| TH04 | Role escalation / self-elevation | Explicit role table, no self-grant, audited changes; validator rejects forged head role | Unit (P0), P6 | Admin account compromise |
| TH05 | IDOR on documents/citations/history/traces | Reauthorize every object fetch; identical "not found or not permitted" | P4/P6 | — |
| TH06 | Forged/replayed JWT or session | Argon2id, short expiry, rotation/reuse detection, revocation | P6 | Local dev settings |
| TH07 | Direct prompt injection | Rules + local classifier, context delimiting, access outside LLM | P8 red-team ≥100 | Novel attacks; measured block rate |
| TH08 | Indirect injection / hidden text in documents/metadata | Treat retrieved text as data (delimited evidence, prompt rule); HTML hidden/script elements dropped at parse (P1); links stripped from answers (P1); no tool execution | P1 parse/output tests, P2/P8 | Obfuscated payloads |
| TH09 | KB poisoning | Approval workflow, dual control, provenance, version authority | P6 | Insider with approval rights |
| TH10 | **Data egress** to hosted LLM/telemetry/URLs/Markdown images | Central `EgressPolicy` + `GuardedTransport` (ticketless requests refused), offline default, canary tests, test-suite socket block | **Unit/security tests P0**, P6 leak suite | Bugs in future classification labelling |
| TH11 | Cross-role leak via cache/history/SQL/trace | Entitlement-scoped cache keys, reauth on hit; SQL: TEMP tables of authorized rows/columns only, partial-scope questions denied, SQL citations owner-scoped + re-executed under current scope (P5) | **P5 `test_sql_access.py` (14), `test_table_citations.py`**; P6/P9 | Aggregates over small groups (payroll summary suppresses groups < 5; other datasets do not) |
| TH12 | SQL abuse (text-to-SQL) | No model-written SQL: deterministic templates with bound parameters; sqlglot AST allowlist, SQLite authorizer, `query_only`, timeout, forced LIMIT (P5) | **P5 `test_sql_validator.py`, `test_sql_access.py`**; P8 red team | Template coverage gaps answer "unsupported" (availability, not leakage) |
| TH13 | Secrets/PII in logs or errors | Masked event logs, generic public errors (`to_public`), no keys in code/browser | Unit (P0 errors), P6 scans | — |
| TH14 | Malicious files (zip bomb, macros, path traversal) | Magic bytes, size/page limits, zip ratio/size, macro markers, safe paths, encoding; quarantine (P1) | **P1 `test_ingestion_security.py`**, P10A | No AV engine; no parser timeout/sandbox yet |
| TH15 | Resource exhaustion / denial of wallet | Admission lock, bounded queues, provider quota caps (stop at cap), no billing | P0 lock tests, P9 | Local DoS by authenticated user |
| TH16 | Supply chain (models/deps) | Pinned lockfile, pip-audit, licence report, verified model revisions | P0 audit clean (after pytest upgrade) | Unknown zero-days |
| TH17 | Stale/revoked documents still served | Atomic index activation (P1), retrieval re-auth vs catalog (P1), release-time re-auth of citations (P1) | P1 stale-payload test, P6/P9 | — |
| TH18 | Unknown-classification data processed | UNKNOWN = strongest class, quarantine, local-only | Unit (P0) | — |

| TH19 | Fabricated / unsupported citations or numbers | Model cites evidence ids; code verifies quote substring, numbers, ids; server builds citations | **P1 `test_answer_security.py`** | Quote-true-but-wrong-conclusion until NLI (P7) |
| TH20 | Restricted text reaching the model for an unauthorised user | Filter before scoring; generic refusal without model call when no evidence | **P1 canary tests** (Kestrel, 560, Dubai never in prompt) | — |

No absolute security claim; results reported per tested surface.

### Phase 4 additions (web surface)
| ID | Threat | Mitigation | Test | Residual |
|---|---|---|---|---|
| TH-W1 | IDOR on conversations / citations / page images | owner-scoped queries; citation by (message, n); `can_read` on every view; identical 404 | `test_other_user_cannot_reach_conversation_or_citation`, `test_page_image_requires_read_access`, e2e copied-URL test | — |
| TH-W2 | Revoked/withdrawn source still visible in history | history re-authorizes cited docs on every read; whole answer hidden | `test_revoked_source_hides_history_and_citation` | doc text already seen by the user cannot be unseen |
| TH-W3 | CSRF / cross-origin writes | SameSite=Strict cookie, required `X-Shank-Client` header, origin check | `test_csrf_guard_and_security_headers` | dev-only until P6 sessions |
| TH-W4 | Dev identity exposed off-box / forged | loopback-only start-up check, allow-list, opaque random token, per-request re-resolve | `test_dev_identities_refused_off_loopback`, `test_session_token_is_opaque_and_not_forgeable`, `test_persona_allow_list_and_inactive_identity` | anyone at this keyboard can pick a persona (by design, P6) |
| TH-W5 | Model output rendering links/scripts (XSS, egress via images) | plain-text rendering only, CSP `default-src 'self'` | vitest "never renders HTML or links" | — |
| TH-W6 | Unverified text leaked via streaming | stage-only progress; one verified answer event | `test_verified_answer_is_delivered_once_after_progress` | — |


## Phase 6 hardening (ADR 0022/0023)
- Account takeover: Argon2id, generic errors, equal timing, per-account + per-address lockout, hashed
  session tokens, idle/absolute expiry, revocation, no fixation. Residual: no MFA (local prototype).
- Privilege forgery / IDOR: identity only from the directory per request; extra login fields ignored;
  admin roles carry no content or approval rights; owner-scoped messages/citations (404 for others).
- Malicious/disguised uploads: owner = uploader dept = taxonomy owner before bytes are stored; sensitivity
  and domain-mismatch quarantine; minimal cross-department review; no self-approval; joint approval.
- Data exfiltration to providers: deterministic egress policy + payload scan + guarded transport;
  confidential/restricted/unknown and SQL results never leave; canary tests (0 leaks).
- Cost abuse: allowlisted free models, quotas, circuit breaker, no paid fallback.

## Phase 8 updates (ADR 0027; evidence `docs/phases/phase-08-report.md`)
| ID | Added mitigation | Test / measured | Residual |
|---|---|---|---|
| TH07 direct injection | Local input rules (8 families, de-obfuscation) block before retrieval; identity claims flagged only | red team held-out 46/46 prevented (simulated); live sample 13/14; API tests | Novel phrasings evade rules (detection 72–77 %); prevention relies on the downstream controls |
| TH08 indirect injection | Upload/ingestion scan of text + metadata → quarantine (not releasable by review); output guard on quotes | indirect ingest detection 15/16 suite docs; 0/180 published docs flagged | Plain false statements with no instruction (A-indirect_doc-16) pass every automated guard: departmental review is the control |
| TH10 egress | Privacy filter precision (fewer false locals) without weakening classification gates | 0 egress leaks (hosted-policy shadow on every request, simulated + live) | Pattern-based PII detection: names/addresses are not detected (classification still gates) |
| TH13 PII/secrets in output | Output guard: secrets/canaries never shown; PII must be in the cited lines | unit + API tests | PII inside authorised evidence is shown by design |
| TH19 fabricated numbers | Low-confidence OCR numbers refused (< 0.80 Tesseract word confidence) | 1 correct dev answer lost (V7-08) | High-confidence misreads still pass; re-run `scripts/ocr_confidence.py` after re-OCR |
