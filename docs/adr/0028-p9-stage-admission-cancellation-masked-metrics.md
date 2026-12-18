# ADR 0028 — Phase 9: per-stage heavy-model admission, cancellable local generation, masked metrics

**Status:** accepted (Phase 9, 2026-12-18) · **Related:** ADR 0006/0013 (RAM admission), 0023/0025 (hosted routing), 0027 (guards)

## Context
Phase 9 profiling (`scripts/profile_p9.py`, `docs/experiments/p9_perf/`) showed that local generation
dominates latency (tens of seconds) while SQL/directory answers take ~0.1 s. Before P9, the API held one
`gen_lock` around the WHOLE answer, so an instant SQL/directory question queued behind a 30–60 s local
generation. Pressing Stop could not interrupt an in-flight Ollama call (it was a blocking
`stream=false` POST). There was no operator view of outcomes, latency, providers or quotas.

## Decision
1. **Admission per stage, not per request.** `HeavyModelLock` (process + cross-process, RAM-checked)
   already wrapped each reranker call and local generation separately; P9 removes the API-wide lock
   around the whole answer and replaces it with a readers-writer `ReindexGate`: answers run concurrently,
   an index swap waits for them. Reranking and the local LLM still never overlap (one heavy model at a
   time); SQL/directory/profile answers and refusals take no heavy lock. Unloading a warm LLM to make room
   for the reranker (`make_room`) now runs *inside* the reranker's admission, so it can never unload a model
   another request is generating with. (First attempt wrapped retrieval in a second admission: the
   non-reentrant lock deadlocked against the reranker's own admission until the 120 s timeout. Unit tests
   passed; the live profile run caught it.)
2. **Bounded waiting.** The lock wait is bounded (`resources.heavy_lock_timeout_s`); on timeout or low
   RAM the answer is "unavailable" (`resource_unavailable` / `retrieval_unavailable`), never a crash.
   The `max_queue` limit on waiting asks is unchanged. Progress reports `queued` when the heavy slot is busy.
3. **Cancellation.** When the API passes a cancel event, Ollama is called with `stream=true` and tokens
   are **buffered in the server** (nothing is shown before verification, so verified-only delivery is
   unchanged). Once tokens flow, a cancel closes the response within one token and Ollama aborts the
   generation; the outcome is `cancelled` (no history entry). **Measured limitation:** Ollama sends no
   response headers until it has read the whole prompt (10–60 s on this CPU), so a Stop during prompt
   reading frees the model only when reading ends (live: 25 s), skipping the 8–20 s generation phase.
   Closing the socket from a watcher thread was tried and did not help (the call is still inside
   `client.stream()` before headers). The browser shows "stopped" immediately either way.
   A total deadline is enforced in the loop (httpx timeouts are per read).
4. **Quota exhaustion is a distinct outcome.** If every eligible hosted provider was skipped for quota
   and the local model fails, `HostedQuotaExhausted` gives an honest, non-sensitive message. Confidential/
   restricted/unknown content is never eligible for hosted, so it raises the ordinary local error
   (tested: no hosted request is made).
5. **Masked request metrics** (`request_metrics`, migration 0005; `observability/metrics.py`):
   outcome class, reason code, intent, local/hosted, provider/model, stage timings, tokens, fallback
   reason codes, guard/admission flags. No actor, question, answer, document id or citation. API
   requests only (`channel=api`); CLI/eval runs do not pollute the dashboard.
   `GET /api/ops/metrics` is for `system_admin` or `security_auditor` (global), audited, and
   confers no content access. Breaker state and today's quota come from the live router/persisted counters.
6. **OCR-confidence on upload.** `ingestion/ocr_lowconf.refresh()` runs after every API reindex for
   missing/changed published scans only (Tesseract inside the admission lock) and reloads the
   verifier's table. Before P9 only the manual script produced it.

## Alternatives rejected
- *Keep the whole-request lock* — simplest, but SQL/directory answers wait 30–60 s behind local generation.
- *Final-answer cache* — not enabled: the isolation/revocation/version-invalidation test matrix does not fit
  this phase safely; the query-embedding cache (`EmbeddingCache`, P1) already exists.
- *Deterministic policy answers without an LLM* — deferred: correct applicability/effective-date/version
  selection would duplicate the verified RAG path, with a high risk of question-specific shortcuts.
- *External monitoring (Phoenix, Prometheus)* — new dependencies; SQLite + React is enough here.

## Consequences
- Hosted answers can now overlap one another. **Closing pass:** quota is now an atomic reservation
  (`QuotaTracker.reserve`: increment-then-verify in one SQLite write transaction under a process lock, holding a
  call + its one retry and the estimated tokens) settled against actual usage (`settle`): success → real tokens;
  429 → requests only; failed/cancelled/unknown → the full estimate is kept. Concurrent callers block on the
  write lock, so simultaneous requests, retries and fallbacks cannot pass a configured limit (tests with 8–20
  threads at the limit).
- A RAG permission denial is still reported as `refused_no_evidence` (deny looks like not-found).
- Tests: `tests/unit/test_p9_resilience.py`, `tests/integration/test_p9_ops.py`.
