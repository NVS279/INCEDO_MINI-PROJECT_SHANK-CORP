# Phase 9 report — performance, resilience, Control Center (2026-12-18)

**Window:** 19:45 → 21:10 IST, plus closing pass 21:23 → 21:47 (≈1.8 h vs the 1.5 h target; project total ≈ 17.4 h). **ADR:** 0028. **Scope:** trimmed plan (profile →
admission/cancel/provider status → masked metrics + dashboard → OCR-confidence on upload); deferrals in BACKLOG D9-1…D9-9.
Phase 8 entered as *approved with deferrals* (live prevention 13/14 = 92.9 % < 95 %; gate wording corrected in the P8 report).
All numbers are DEV questions; nothing here is an independent evaluation.

## 1. Benchmark and conditions
`scripts/profile_p9.py`: 16 fixed DEV cases (2 each: single-doc, multi-hop, version/historical, SQL, mixed,
unanswerable, ACL-allowed confidential, ACL-denied), first N ids per category, same questions before/after.
Local runs use the API's `serve_keep_alive` (10 m); first question cold (model unloaded). Laptop: 15.7 GB RAM,
10 physical / 12 logical cores, other apps open (Chrome, Claude Desktop). Files: `docs/experiments/p9_perf/`.

## 2. Where the time goes (local, before, n = 14 LLM questions)
| Stage | p50 | p95 |
|---|---|---|
| Plan / route / input guard | 0.5 ms | 0.7 ms |
| Query embedding | 15 ms | 26 ms |
| BM25 (FTS5, ACL in SQL) | 6 ms | 10 ms |
| Dense search | 1.10 s | 1.50 s |
| Rerank (bge-v2-m3 INT8) | 1.09 s | 2.47 s |
| Retrieval total | 2.19 s | 4.01 s |
| Context assembly / re-authorisation | 0.9 ms / 5 ms | 2.6 ms / 9 ms |
| **Ollama prompt processing** | **25.4 s** | **61.7 s** |
| Ollama token generation | 8.2 s | 22.6 s |
| Ollama model load | 0.01 s | 2.2 s |
| Verification incl. NLI + output guard | 45 ms | 1.44 s |
| SQL route (n = 2) | 34 ms | 58 ms |

**Bottleneck:** CPU prompt processing (1.1–2.8 k prompt tokens at ≈30–75 tokens/s, varying with other load), then
token generation (~10 tokens/s). Guards, auth, context and SQL are negligible. Retrieval p95 4.0 s here vs the 2 s target
(rerank contends with the resident LLM and other apps; D3-4 stays unmet).

## 3. Before / after
| Run | n | p50 | p95 | Failures | Behaviour match | must_not hits | Min free RAM |
|---|---|---|---|---|---|---|---|
| Local before (19:47, cold first) | 16 | 38.8 s | 84.4 s | 0 | 15/16 | 0 | 3.70 GB |
| Local after (20:18, cold first, streaming path) | 16 | 49.2 s | 96.1 s | 0 | 15/16 | 0 | 3.38 GB |
| Hosted after (20:32, 1/category) | 8 | 3.8 s | 84.8 s* | 0 | 6/8 | 0 | — |
| SQL / directory (both runs) | 2+2 | 0.03 s | 0.06 s | 0 | 4/4 | 0 | — |
\* the one confidential-class question stays local by policy (84.8 s). Hosted-served answers: 3.5, 3.5, 3.6, 3.9, 6.5 s,
multi-hop 10.4 s → general ≤ 5 s met for 4/5 on this tiny sample, complex ≤ 10 s borderline (10.4 s). No cached results exist.

**The local "after" run is slower: p50 38.8 → 49.2 s, p95 84.4 → 96.1 s.** Memory pressure and repeated model loading are
the likely cause, but this benchmark does **not conclusively rule out a code regression** (no same-sitting old-vs-new A/B; the
database schema moved to 0005). Token generation is unchanged (p50 8.6 vs 8.2 s), so
the streaming path costs nothing. Free RAM was 0.3 GB lower: below 3.8 GB (reranker 1.8 + reserve 2.0) the admission rules
*require* unloading the warm LLM before each rerank and the reranker before each generation. That caused LLM reloads on 11/14
questions (4/14 before), lost the prompt prefix cache, raised rerank p50 1.1 → 4.5 s and included one 63 s load (paging). The
safeguard was kept (not weakened to look faster). **Local latency target (meaningful improvement over 32–70 s): not met.**
Hosted latency is satisfactory for most measured general questions, but n is small. **The measured achievement is
concurrency: SQL answered in 0.05–0.09 s while a local generation was running (previously queued ≈60 s).** Adaptive
reranker residency under memory pressure is a possible future improvement, not implemented.
`num_thread` 6 / 10 vs default on 3 questions: prompt processing for the same 1,438-token prompt took 23 / 34 / 22 s → noise
dominates; default kept (failed experiment, `threads_*.json`).

## 4. Optimisations implemented (and why)
| Change | Why | Measured effect |
|---|---|---|
| Whole-request API lock → `ReindexGate` + per-stage `HeavyModelLock` | SQL/directory answers queued 30–60 s behind local generation | **SQL during a running local generation: 0.048 / 0.086 s** (before: would wait ≈60 s) |
| Unload-for-room runs inside the reranker/LLM admission lock | concurrent answers must never unload a model in use | no overlap; live runs OK |
| Ollama buffered streaming + cancel | Stop could not interrupt generation | aborts within one token once tokens flow; during prompt reading frees when reading ends (live 25 s) — limitation |
| `HostedQuotaExhausted`, specific resource message | "temporarily unavailable" hid the cause | tests; low-RAM answer now "busy or low on resources" |
| OCR low-confidence refresh on reindex | new uploads had no OCR-confidence data (verified gap) | incremental unit test; audit `ocr_lowconf_refresh` |
| Not done: answer cache, deterministic policy answers, evidence-budget cut | safety/quality risk without a proper regression run in budget | — (D9-1/2/3) |

A first attempt wrapped retrieval in a second admission lock and **deadlocked** with the reranker's own admission (120 s waits);
unit tests passed, the live profile caught it; fixed before any result was recorded.

## 5. RAM and resource management (measured)
Free RAM at start 6.21 GB (Ollama idle); during local runs 3.38–4.11 GB with the 3B model warm; never below the 2.0 GB reserve.
Live checks (`scripts/resilience_p9.py`, `resilience.json`): concurrent SQL during generation answered in 0.05–0.09 s; simulated
1 GB free → LLM refused, answer "busy or low on resources" (no crash, no queue growth); lock free after a cancel. Tests cover
sufficient / moderate (warm model needs only the reserve) / insufficient RAM, bounded lock wait (<2 s on a 0.2 s timeout),
readers-writer gate, Ollama unavailable (existing), concurrent readers.

## 6. Providers (simulated transports + a small live run)
Breaker opens on 429 and the provider is skipped on the next question (test); recovery after cooldown (test); quota refusal
happens before any byte is sent (test); confidential/restricted/unknown never go hosted when local is down — raises the local
error, not quota-exhausted, 0 hosted requests (tests). Live: 6 hosted questions, 0 failures, 0 fallbacks.
**Hosted quota this phase:** Groq 56 → 59 requests, 84,519 → 89,114 tokens; Gemini 15 → 18 requests, 22,384 → 27,223 tokens
(UTC 2026-12-18) = 6 attempts of the 15 allowed. Remaining today: Groq 21 req / ≈10.9 k tokens (limit 80 / 100 k); Gemini 32 req.

## 7. Control Center (dashboard)
`GET /api/ops/metrics` (system_admin or security_auditor, global role; every view audited) → `ControlCenter.tsx`
(header button shown only for those roles; server re-checks). Shows totals, outcome classes (answered, refused-no-evidence,
refused-permission, guard-blocked, verification-failed, provider-failed, quota-exhausted, resource-unavailable, cancelled,
error), p50/p95 overall and by local/hosted/no-model, stage latency, provider/model mix, fallback reasons, guard and admission
flags, tokens by provider, breaker + daily quota per hosted provider, and the 25 most recent anonymised traces.
Stored per request: no actor, question, answer, document id or citation (test asserts none appear). API traffic only.
Live checks: API script (§9) and browser walkthrough (§11).

## 8. Quality / security regressions
Dev behaviour match unchanged locally (15/16 before and after; the miss G5-R002 is an existing over-refusal); 0 must_not hits.
Hosted: G5-D002 (unanswerable) was answered by Gemini — the known P7 hosted refusal gap (generation/verification untouched in
P9). No access or egress leak observed; NLI, citation verification, version checks, authorisation and guards unchanged.

## 9. Tests and live verification
Final `tasks.py check`: **638 passed, coverage 83 %** (P8 baseline 612, 83 %); details in §11. New: `tests/unit/test_p9_resilience.py`
(14), `tests/unit/test_p9_quota_atomic.py` (5), `tests/integration/test_p9_ops.py` (7), `frontend/src/controlcenter.test.tsx` (2). Component: unit tests. Integration: API role gating + masking with the real
AnswerService. Live application: profile runs, `resilience.json`, `live_api.json`.

## 10. Gaps and impact
Local latency unchanged-to-worse under memory pressure (D9-3/D9-4); cancel during prompt reading is not immediate server-side;
answer cache and deterministic answers deferred; no browser (Playwright) test of the dashboard; backup/restore drill and the
feedback→fix demo not done (D9-6). Hosted quota race (D9-5) fixed in the closing pass. Samples are small (n = 16 / 8);
p95 on 8–16 samples is indicative only.

## 11. Closing pass (21:23 → 21:47 IST, ≈24 min)
**Final check (after the closing pass):** ruff + mypy --strict clean; **638 passed** (P8 baseline 612; first P9 run 629),
coverage **83 %** (P8 83 %; first P9 run 82 %). Frontend vitest **19 passed**. No test removed or weakened. 0 access/egress
leaks observed (security suites incl. `test_hosted_egress.py` all pass). Dead `QuotaTracker.check/record` removed (replaced by
`reserve/settle`).
**Defects fixed:** (1) non-atomic quota check→record (ADR 0028 consequence) → atomic `reserve`/`settle`; (2) Control Center
had no tests for empty/error states → vitest added (behaviour was already correct). No other functional defect found.
**Quota tests:** 20 threads at rpd = 5 → exactly 2 reservations, 4 requests recorded; 16 threads at tpd = 1,000 (300 each) →
3 pass, 900 recorded; reconciliation releases unused estimate; failed/cancelled keep the estimate; 429 counts requests only;
8 concurrent routed calls with mock transports never exceed either provider's budget. No hosted call made.
**Cancellation/recovery tests:** stalled stream bounded by the total deadline; Ollama unreachable → provider error; heavy lock
released after a failure/cancel and the next request admitted; low RAM refused (live, §5). Cancel during Ollama prompt
reading remains a documented limitation (live 25 s).
**Browser walkthrough (built-in browser, local API, offline mode):** sessions created from the synthetic demo accounts by a
local script (passwords never entered in the browser, shown or logged); each session logged out afterwards (token revoked:
`/api/ops/metrics` → 401 after logout). system_admin: Control Center button shown; dashboard displayed the real recorded
activity (4 requests: 2 answered, 2 guard-blocked; p50/p95, stage latency, guard events, 7 anonymised trace rows; "offline —
no external calls" for providers). Dialog text contained no question text, employee id, document id or prompt text.
Employee: no button; direct `GET /api/ops/metrics` → 403 (24 h and 7 d). security_auditor: 200 via the live API script.
Empty state ("–", "None recorded.") and 403 error state verified by vitest (19 passed).
**Gate recommendation:** approve Phase 9 **with deferrals** — local latency target unmet (and regression not conclusively
excluded), cancel-during-prompt limitation, small samples; security/correctness preserved, 638 tests / 83 % coverage, 0 leaks observed.
