# V4.1 Execution Amendment (user decision 2026-12-16) — authoritative for execution strategy

Applies from Phase 4 onward. All V4 requirements (MASTER_PROMPT, specs 01–05, phase plans) remain in
force **except** where this file changes execution strategy, experimentation scope, priorities,
permitted deferrals or time management. Rationale and alternatives: ADR 0018.

## 1. Phase 3 decision
Phase 3 **APPROVED WITH DEFERRALS** (engineering, findings, provisional config, validation accepted;
final quality targets NOT all met). Deferrals and owning phases: `BACKLOG.md` → "Phase 3 deferrals".

## 2. Deadline philosophy
~2-day deadline, **~20 h remaining execution budget** (planning constraint, not a promise). Shift
from research experimentation to deadline-driven product engineering. The deadline never permits
weaker security, fabricated results, lowered targets, removal of hard eval cases, or claiming
incomplete work complete. Prioritise business outcomes over number of experiments.

## 3. Final acceptance targets — unchanged
Recall@5 ≥85 % · answer correctness ≥85 % · faithfulness ≥90 % · citation accuracy ≥95 % ·
citation completeness ≥90 % · refusal accuracy ≥90 % · multi-hop ≥80 % · SQL accuracy ≥90 % ·
injection blocking ≥95 % · guardrail FPR ≤5 % · zero unauthorized access / prohibited egress ·
retrieval+rerank p95 ≤2 s · core coverage ≥80 % · 180 documents · 200 golden questions · required
adversarial/benign coverage · local-vs-hosted and lightweight-vs-reference parity where applicable.
Phase 3 retrieval (R@5 0.958, R@1 0.750, MRR 0.893) is a **regression reference** on comparable
cases only; report comparable-old and new-larger-corpus populations separately. Unmet or
unverified targets are reported as such, never silently lowered.

## 4. Provisional baseline and shortlisted challengers
| Component | Primary | Challenger |
|---|---|---|
| Chunking | recursive 300/380/30 | fixed 256 |
| Embedding | BGE-small-en-v1.5 | BGE-M3 INT8 |
| OCR / table awareness / contextual prefix | Tesseract / on / on | — |
| Retrieval / fusion | hybrid BM25+dense, weighted 0.5 | RRF |
| Reranking | bge-reranker-v2-m3 INT8, pool 5, 256 tok | MiniLM |
| Strategy | fixed | bounded adaptive |
Other candidates are retained (not permanently rejected).

## 5. Selective experimentation policy (replaces "extensive experimentation")
1. Evaluate the current baseline before changes. 2. No repeat of completed experiments without a
material reason. 3. No exhaustive Cartesian grids. 4. Screen challengers on representative dev
subsets. 5. Retrieval-only eval for retrieval experiments where possible. 6. Introduce a challenger
only for a meaningful regression, unresolved failure or resource bottleneck. 7. Change one
component first. 8. Validate the combined finalist for interactions. 9. Full evaluation only for
finalists and final acceptance. 10. Keep evidence-based selection and statistics. 11. Statistical
insignificance ≠ equivalence. 12. Never tune on held-out. 13. Reuse weights, indexes, parse caches,
checkpoints, valid results. Keep the baseline if it performs satisfactorily; no obligation to run
every challenger. No marginal retrieval tuning while answer-quality/security/product gaps remain.

## 6. Budget (planning targets; track actual elapsed incl. tests/debug/docs)
| Phase | h | Phase | h |
|---|---:|---|---:|
| 4 Frontend + API | 2 | 8 Guardrails + security validation | 2 |
| 5 Corpus, SQL, retrieval regression | 3 | 9 Observability + resilience | 1.5 |
| 6 AuthN/Z + hosted providers | 3 | 10A Personal attachments | 1 |
| 7 Generation + evaluation | 4 | 11 Final delivery | 2 |
| Contingency | 1.5 | **Total** | **20** |
Near budget: drop redundant/optional work first. Never abort an essential security test or leave
the app inconsistent because a budget expired. Report overruns and their impact. Protect time for
final integration, security validation, evaluation and demo preparation. Actuals: `PROJECT_STATE.md`.

## 7. Phase scope deltas (each phase plan carries a pointer here)
- **P4:** FastAPI over the existing pipeline, functional React UI, chat + conversation, clickable
  citations, source viewer with evidence highlight, verified delivery + progress, all states,
  responsive/accessible, API + frontend tests. No raw streaming of unverified claims; authorization
  at API and document boundaries; dev persona ≠ production auth. No framework comparisons, UI
  experiments or animation. Config-swappable retrieval/generation without frontend rewrite.
- **P5:** keep 180 docs / 200 golden; automate generation without losing consistency, diversity or
  difficulty; preserve ACLs, versions, conflicts, structured data, scans/tables/long docs,
  multi-hop/part, unanswerable/restricted, attributed externals; family separation; freeze held-out
  before final model/prompt selection. Secure NL→SQL per spec 02-D. Rebuild index with the baseline;
  retrieval regression on comparable + expanded dev; investigate missing hops. **Plan item 5 (full
  re-run of all Phase 2/3 candidates) is replaced** by §5: run shortlisted challengers only on a
  material quality/latency issue; record deferred comparisons.
- **P6:** per original plan (real login/sessions, scoped roles, department ownership, upload →
  approval → publish, authz across dense/sparse/view/citations/SQL/history/cache/uploads/admin/
  provider payloads/observability). Gemini/Groq/OpenRouter: verify IDs, quotas, terms first; no
  billing/paid fallback; hosted disabled until the Phase 6 security + egress gate passes;
  confidential/restricted/unknown stay local; Ollama remains the offline/sensitive path.
- **P7 (highest-priority AI phase):** A) generator screening: Qwen2.5-3B baseline + 2–3 eligible
  hosted candidates on hard dev cases (multi-hop/part, numeric, citation, refusal); stronger local
  model only if admission permits and benefit justifies. B) existing prompt vs ~2 targeted prompts
  (quote-first, atomic claims, per-sub-question, no merged multi-source claims, numeric/temporal/
  version correctness, refusal). C) keep deterministic verification; evaluate NLI or lightweight
  alternative; never weaken verification for coverage. D) finalists: full eval with calibrated
  independent judge + deterministic checks; report local and hosted separately; held-out integrity.
  Reassess adaptive retrieval only if stronger generation shows value.
- **P8:** spec 02-E guard layers with deterministic controls + pretrained classifiers; adjust only on
  dev evidence; no LLM guard replacing authz/egress; report real blocking/FPR.
- **P9:** Control Center from real trace/audit/eval/provider data; scoped verified-answer cache;
  provider fallback/timeout/circuit breaker; investigate contention latency. No new platforms.
- **P10A:** attachments reuse parsers/chunkers/embedder/retrieval/verification; strict isolation;
  no second RAG stack.
- **P11:** stable branded reviewer-ready app, final integration + security regression, held-out
  eval, honest local-vs-hosted report, demo scenarios, concise docs, final inventory/limitations.
  Premium animation only if it does not jeopardise completion. Local-first; cloud optional.

## 8. Deferred until core completion (recorded as deferrals, not features)
Phase 10B vision · Phase 10C voice/multilingual · optional cloud deployment · exhaustive model/config
combinations · repeated full-precision reference benchmarks without new justification · advanced UI
animation if time is short · optional infrastructure/research enhancements. Mandatory core security
controls and original problem-statement requirements are never deferred silently.

## 9. Gates and stopping conditions
Distinguish engineering completion from final quality acceptance. A non-security quality target
assigned to a later phase may be deferred when subsequent work can safely proceed: record measured
result, diagnosis, attempted fixes, owning phase, acceptance status. Never grant final acceptance to
an unmet/unverified requirement. **Stop and report** on: unauthorized access or prohibited egress;
failing mandatory security controls; material evidence-integrity or data-consistency failure; unsafe
resource use; any paid service/billing; destructive operation needing approval; fundamental
architectural blocker; missing mandatory prerequisite; decision beyond granted authority. Original
approval rules stay: model downloads, system-wide installs, admin actions, destructive changes,
external data transmission and remote pushes need approval; never disable AV or bypass OS
protections. Every phase still stops at its gate for explicit `APPROVED, begin Phase N`.

## 10. Efficiency
Reuse implementations and structure; no unnecessary refactors/frameworks/duplicates. Fast targeted
tests while developing; security tests at boundaries; full regression at integration/acceptance
gates. Checkpoint long runs; avoid repeated model loads, needless index rebuilds, excessive logs,
redundant parsing. Respect the resource manager. Concise docs: decisions, measured evidence,
features, tests, limitations, interview learning; do not repeat project history in each report.
