# Architecture (final, Phase 11B — all boxes are built; parent expansion exists but is not wired. One-page view: README.md)

## Components
```mermaid
flowchart LR
  CLI[Dev CLI ask.py ✅ P1] --> SVC[AnswerService ✅]
  UI[React UI ✅ P4/P11A] --> API[FastAPI ✅ P4]
  API --> SVC
  SVC --> DIR[Directory → trusted UserContext ✅]
  SVC --> QP[Query plan ✅ P3: router 11 intents, follow-up rewrite, glossary, FY/quarter dates]
  SVC --> AD[AdaptiveRetriever ✅ P3: ≤3 subqueries, ≤2 corrections, deadline, sufficiency]
  AD --> HY[HybridRetriever ✅ P3: dense + BM25 → weighted fusion → re-auth → rerank]
  HY --> RET[DenseRetriever ✅ access + as-of filter, re-auth, version select]
  RET --> QD[(Qdrant embedded ✅ revisioned collections)]
  RET --> CAT[(SQLite catalog ✅ documents/chunks/approvals/audit)]
  HY --> FTS[(FTS5 BM25 ✅ P3: fts_rev table, ACL + dates in SQL)]
  HY --> RR[Cross-encoder reranker ✅ P3, under HeavyModelLock]
  SVC --> CTX[Context assembly ✅ P3: dedupe, table trim, budget, authority + conflict notes]
  SVC --> LOCK[HeavyModelLock ✅]
  SVC --> OC[OllamaClient ✅] --> EG{EgressPolicy ✅} -->|loopback only| OLL[Ollama qwen2.5:3b]
  EG -. public/internal only .-> HOST[Groq → Gemini free tier, opt-in profile hosted ✅ P6]
  SVC --> VER[Verification ✅ quote/number/unit/entity/claim-form/range + local NLI P7] --> CIT[Server-built citations]
  ING[Ingestor ✅] --> SAFE[Safety checks] --> PARSE[Parsers + Tesseract OCR ✅ P2] --> PC[(Parse cache ✅ P2)]
  PARSE --> CH[Chunker registry ✅ recursive/fixed/parent-child/semantic, table-aware] --> CAT
  IDX[index_build ✅] --> EMB[Embedder catalogue ✅ bge-small selected; no-truncation guard] --> QD
  RET -.-> PAR[Parent expansion ✅ P2, not wired: re-checks ACL + version]
  EXP[Experiment runner ✅ P2] --> WS[(Isolated workspaces: own SQLite + Qdrant per variant)]
  WS -. read-only copy of published docs + ACLs .- CAT
```

## Request flow (target)
authenticate → trusted user context → input guard → route → authorized dense+sparse/SQL retrieval
→ rerank → evidence sufficiency + privacy gate → eligible LLM (egress check per attempt) →
schema/quote/claim/NLI verification → verified answer + server-built citations. Every stage traced
with the request ID (`core/request_context.py`).

## Egress decision (implemented)
```mermaid
flowchart TD
  A[outbound request] --> T{has egress ticket?}
  T -- no --> D[deny]
  T -- yes --> L{loopback host?}
  L -- yes --> OK[allow]
  L -- no --> O{offline mode?}
  O -- yes --> D
  O -- no --> G{Phase 6 gate or approved probe?}
  G -- no --> D
  G -- yes --> P{provider enabled + eligible + host matches?}
  P -- no --> D
  P -- yes --> C{strongest class}
  C -- confidential/restricted/unknown --> D
  C -- internal --> I{item approved AND config allows?}
  I -- no --> D
  I -- yes --> S
  C -- public --> S{PII/secret scan passed?}
  S -- no --> D
  S -- yes --> OK
```

## Ingestion flow (implemented P1; upload API/UI P6)
```mermaid
flowchart TD
  M[metadata row + uploader] --> S{submit: L3-L5 in owner dept?}
  S -- no --> R[rejected, audited, nothing stored]
  S -- yes --> C{safety: type, size, magic, zip, macros, encoding}
  C -- fail --> Q[quarantined, audited, no chunks]
  C -- ok --> D{same sha + published + same parser/chunker version?}
  D -- yes --> U[unchanged]
  D -- no --> P[parse (+OCR in heavy lock) → normalise with offsets]
  P --> G{empty / encrypted / low OCR conf / unknown class?}
  G -- yes --> Q
  G -- no --> K[chunk → in_review]
  K --> A{approvals: head or delegate of every owner dept, ≠ uploader}
  A -- missing --> W[stays in_review]
  A -- ok --> PUB[published]
  PUB --> IX[index_build: embed → new Qdrant collection → count check → activate]
```

## Query flow (implemented P1, extended P3)
P3 inserts, after step 1: route (non-retrieval intents get a static/honest reply: no retrieval, no
model) → standalone rewrite from the same user's earlier questions → glossary terms for BM25 →
adaptive retrieval (each subquery and correction goes through the hybrid retriever with the
trusted user context) → optional abstention when evidence is insufficient → context assembly. After
verification, an answer-relevance check refuses quote-verified answers to a different question.
Fail-closed points: BM25 table inconsistent with the dense revision ⇒ "unavailable"; reranker
unavailable ⇒ fused order, recorded in `degraded`.

1. `Directory.resolve(employee_id)` builds the trusted principals (never from the question text).
2. `parse_temporal` → as-of date, compare intent, or a fiscal-year range [1 Apr, 31 Mar] (P2).
3. Qdrant search with one filter: principals ∩ ACL, published, known classification, effective window
   (point in time, or overlap with the FY range).
4. Re-authorise each hit in SQLite (`can_read`); select one policy version per policy_id (all versions in
   force during a FY range).
5. No evidence ⇒ generic refusal (no model call). Else prompt with E1..En, JSON schema, temp 0,
   inside the heavy-model lock; egress ticket checked per request.
6. Verify quotes/numbers/ids; strip links; (P7) claim form, unit binding, entity alignment, range
   check for question values, then local NLI (contradiction / negation flip) — deterministic first,
   NLI can only remove claims (ADR 0024); re-authorise cited docs; build citations from the catalog.
7. Status answered / partial / refused / unavailable; audit records only a question hash + length.

## Web request flow (implemented P4, ADR 0019)
```mermaid
sequenceDiagram
  participant B as Browser (React, same origin)
  participant A as FastAPI (127.0.0.1:8000)
  participant S as AnswerService (thread; P9: concurrent, heavy stages admitted)
  participant H as History (SQLite)
  B->>A: POST /api/conversations/{id}/ask (cookie + X-Shank-Client)
  A->>A: token -> employee -> Directory.resolve (every request); owner check
  A->>H: store user turn; load own earlier questions
  A-->>B: SSE accepted, progress{stage}...
  A->>S: ask(question, employee, history, progress, cancel)  [ReindexGate.read]
  S-->>A: verified + re-authorized AnswerResult
  A->>H: store shown text + server citations (doc_id, span, quote)
  A->>H: re-read through authorizing path
  A-->>B: SSE answer{message} (once)
  B->>A: GET /api/messages/{mid}/citations/{n}
  A->>A: owner + can_read; resolver: span -> page boxes / text span
  A-->>B: SourceOut; B->>A: GET page PNG (can_read again)
```

## Phase 9: concurrency, admission, cancellation, Control Center (ADR 0028)
- **Gate vs. lock.** `ReindexGate` (readers-writer): answers are readers, an index swap is the writer.
  `HeavyModelLock` (thread + file lock, RAM check, bounded wait) is taken per heavy stage: each reranker call
  (which may unload a warm LLM via `make_room` *inside* the lock) and each local generation. SQL, directory,
  profile answers, guards and refusals take no heavy lock, so they are not queued behind a generation.
- **Cancel.** API cancel event → `AnswerService.ask(cancel=)` → `OllamaClient` streams into a server buffer and
  closes the response on cancel (Ollama aborts); nothing unverified is shown.
- **Metrics.** `AnswerService.ask` → `MetricsStore.record` (API channel only) → `request_metrics` (masked) →
  `GET /api/ops/metrics` (system_admin | security_auditor, audited) → `ControlCenter.tsx`. Breaker/quota view from
  `RoutedLLM.status()` + persisted `provider_usage`.
- **OCR confidence.** API reindex → `ingestion.ocr_lowconf.refresh` (missing/changed scans) → `AnswerService.reload_ocr`.

## Phase 6: sign-in, governance and routed generation (ADR 0022, 0023)
```mermaid
flowchart LR
  L[POST /api/auth/login] --> C[Argon2id verify + throttle] --> SS[(auth_sessions: sha256 token)]
  R[Every request: cookie] --> SS --> D[Directory.resolve -> UserContext]
  U[Upload] --> G{owner = uploader dept = taxonomy owner?} -- no --> X[403, nothing stored]
  G -- yes --> Q{sensitivity / domain mismatch?} -- yes --> QU[quarantine + minimal cross review]
  Q -- no --> RV[in_review] --> AP[approval by head/delegate of every scope, never uploader]
  AP --> PB[published] --> IX[atomic reindex under answer lock]
  PB --> RT[retire / narrow ACL: immediate via can_read, then reindex]
  A[AnswerService] --> E{egress: PUBLIC, or INTERNAL synthetic + opt-in, scan clean?}
  E -- yes --> HP[groq -> gemini -> openrouter: breaker, quota incl. est. tokens]
  E -- no --> LO[Ollama under RAM admission]
  HP -- fail/quota --> LO
```
- SQL results never reach a model. History re-authorizes every source on every read (whole answer
  hidden if any source or data grant is no longer allowed); follow-up context uses only the
  user's own earlier questions, never stored answers.
- The "why" panel shows the provider and model that actually served, local or hosted, and fallbacks.

## Data model (Phase 1)
Alembic 0001 `app_meta` (also holds `active_index`); 0002 `documents` (metadata, ACL principals,
lifecycle, policy version + effective dates, sha256, parser version, normalised text),
`chunks` (exact offsets, section path, locator), `approvals`, `audit_events` (hash chain),
`embedding_cache`. Qdrant payload mirrors only filter fields (doc_id, read/deny principals, lifecycle,
classification, eff_from/eff_to as yyyymmdd ints); citation text always comes from SQLite.

## Retrieval configuration (Phase 2, measured — `docs/EXPERIMENTS.md`)
Embedding input = `title > section path` + chunk text (contextual prefix, never part of citation
text); chunks are exact slices of the normalised document; table rows are packed whole and never
mixed with prose; the embedder refuses inputs above its token limit instead of truncating. Each
chunker/embedder/prefix setting is part of the index revision, so an index is never reused across
configurations and embedding spaces are never mixed. Experiments run in isolated workspaces
(ADR 0011); production is read-only to them.

## Phase 10: personal attachments (ADR 0030, flag `attachments.enabled`)
```
POST /api/conversations/{cid}/attachments  (session + CSRF header + owns(cid))
  -> extract.validate (allowlist, size, magic) -> private temp dir -> safety.check_file (corpus checks)
  -> ingestion parser | Tesseract image OCR (heavy-model lock) -> normalize -> limits -> injection scan
  -> production chunker -> query embedder (uncached) -> var/attachments.sqlite (owner, cid)   [raw file discarded]
POST /ask  -> atts.context(owner, cid) (None => pre-P10 path, unchanged)
  -> "this file"/intent attachment: AttachmentContext.evidence (cosine top-4) only
  -> otherwise: normal routing + retrieval, attachment chunks appended (cos >= 0.62)
  -> _generate (CONFIDENTIAL => local model) -> verify -> guards -> release re-auth (catalog + attachment store)
```
Attachments never enter the company catalog, index, FTS or embedding cache; deleting an attachment or
its conversation withdraws answers citing it (history re-authorization).

## UI architecture (Phase 11A, ADR 0029)
- One React tree: `App` → `LoginForm` | `PersonaGate` | `Workspace` (sidebar + main). Main shows the **welcome**
  layout (`BrandReveal` + greeting + `Composer` + suggestions) while the conversation is empty, otherwise the
  message list + bottom `Composer`. Overlays: `SourceViewer` (citation drawer), `Governance`, `ControlCenter`.
- State lives in `Workspace` (conversation, messages, SSE stage, `revealKey`). `revealKey` changes only on
  *New conversation*, which is the only thing that replays the reveal.
- `BrandReveal` lazily imports three.js, draws into a temporary `position:fixed; pointer-events:none` canvas aligned
  to the measured O, and disposes everything after ≈2.2 s. No WebGL / reduced motion → static wordmark.
- Security invariants unchanged: answers arrive only as verified SSE `answer` events; answer text is rendered as text
  nodes only; every source/table is fetched from a re-authorising endpoint on open; role-based navigation is a hint.
