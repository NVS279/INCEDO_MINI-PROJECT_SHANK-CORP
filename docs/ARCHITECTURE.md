# Architecture (Phase 0 skeleton — boxes marked ⏳ are not built yet)

## Components
```mermaid
flowchart LR
  UI[React UI ⏳ P4] --> API[FastAPI ⏳ P1]
  API --> AUTH[Auth + entitlements ⏳ P1/P6]
  API --> ROUTER[Router / query guard ⏳]
  ROUTER --> RET[Authorized retrieval ⏳]
  RET --> FTS[(SQLite FTS5 BM25 ✅ probe)]
  RET --> QD[(Qdrant embedded ✅ probe)]
  RET --> SQL[(SQLite views / safe SQL ⏳ P5)]
  ROUTER --> GW[ProviderGateway ✅ contract]
  GW --> EG{EgressPolicy ✅}
  EG -->|loopback| OLL[Ollama local LLM ⏳ benchmark]
  EG -->|public + gate only| HOST[Gemini / Groq — disabled]
  LOCK[HeavyModelLock ✅] -.admits.-> OLL
  CFG[Config YAML+Pydantic ✅] -.-> API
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

## Ingestion flow (design, P1–P6)
validate upload → check declared owner/action vs server scope (reject early) → quarantine →
safe extraction + advisory domain classification → mismatch ⇒ reject/quarantine → owner (+co-owner)
approvals → versioned publish → staged index build → atomic activation / invalidation.

## Data model (Phase 0)
`app_meta(key, value, updated_at_utc)` (Alembic 0001). Canonical CSVs: employees, teams,
role_assignments; corpus plan. Tables for documents/chunks/ACL/audit arrive in Phase 1.
