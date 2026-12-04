# Threat model (Phase 0 baseline; hardened in P6, attacked in P8)
STRIDE + LLM-specific. "Test" = where it is (or will be) verified. Residual risk stated honestly.

| ID | Threat | Mitigation (design) | Test / phase | Residual risk |
|---|---|---|---|---|
| TH01 | **Wrong-owner upload** (Services head publishes Finance doc) | Authoritative owner/action scope check before intake; generic error; no raw bytes retained | P1 baseline, P6 matrix | Misconfigured grants |
| TH02 | Disguised mismatch (declares Ops, content is Finance) | Classifier mismatch → reject/quarantine; minimal review request to Finance; no metadata leak | P6 labelled cases | Classifier false negatives → still never auto-publish |
| TH03 | Forged department/ACL/egress metadata from client | Server ignores client values without policy validation | P1/P6 | — |
| TH04 | Role escalation / self-elevation | Explicit role table, no self-grant, audited changes; validator rejects forged head role | Unit (P0), P6 | Admin account compromise |
| TH05 | IDOR on documents/citations/history/traces | Reauthorize every object fetch; identical "not found or not permitted" | P4/P6 | — |
| TH06 | Forged/replayed JWT or session | Argon2id, short expiry, rotation/reuse detection, revocation | P6 | Local dev settings |
| TH07 | Direct prompt injection | Rules + local classifier, context delimiting, access outside LLM | P8 red-team ≥100 | Novel attacks; measured block rate |
| TH08 | Indirect injection / hidden text in documents/metadata | Treat retrieved text as data; scan at ingestion; no tool execution from content | P2/P8 | Obfuscated payloads |
| TH09 | KB poisoning | Approval workflow, dual control, provenance, version authority | P6 | Insider with approval rights |
| TH10 | **Data egress** to hosted LLM/telemetry/URLs/Markdown images | Central `EgressPolicy` + `GuardedTransport` (ticketless requests refused), offline default, canary tests, test-suite socket block | **Unit/security tests P0**, P6 leak suite | Bugs in future classification labelling |
| TH11 | Cross-role leak via cache/history/SQL/trace | Entitlement-scoped cache keys, reauth on hit, row/field SQL views | P5/P6/P9 | — |
| TH12 | SQL abuse (text-to-SQL) | Read-only authorized views, AST validation, no raw DB handle for model | P5 | — |
| TH13 | Secrets/PII in logs or errors | Masked event logs, generic public errors (`to_public`), no keys in code/browser | Unit (P0 errors), P6 scans | — |
| TH14 | Malicious files (zip bomb, macros, path traversal) | Magic bytes, size/page limits, no macros, safe paths, optional ClamAV hook | P2/P10A | No AV engine guaranteed |
| TH15 | Resource exhaustion / denial of wallet | Admission lock, bounded queues, provider quota caps (stop at cap), no billing | P0 lock tests, P9 | Local DoS by authenticated user |
| TH16 | Supply chain (models/deps) | Pinned lockfile, pip-audit, licence report, verified model revisions | P0 audit clean (after pytest upgrade) | Unknown zero-days |
| TH17 | Stale/revoked documents still served | Atomic index activation, invalidation of cache/citations on change | P6/P9 | — |
| TH18 | Unknown-classification data processed | UNKNOWN = strongest class, quarantine, local-only | Unit (P0) | — |

No absolute security claim; results reported per tested surface.
