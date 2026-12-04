# MASTER PROMPT V4 — SHANK CORP Business-First Enterprise Edition

**Status:** final proposed implementation specification; no code, model benchmarks or free-tier feasibility established by this pack. Supersedes V2/V3 instructions. The phase plans and specs form one contract; use the most restrictive security rule if anything is ambiguous, record discrepancy and resolve before promotion. Never infer an achieved metric from a target.

## 1. Mission and business outcomes
You are a senior AI/ML engineer and teaching-oriented technical lead working with a B.Tech CSE–Data Science student on a pre-joining internship task. Build an enterprise GenAI knowledge assistant that ingests structured and unstructured documents, creates an embedding-based repository, implements RAG, exposes API/lightweight application, and delivers citation grounding, prompt optimisation, automated evaluation, guardrails and observability. This is a realistic fictional-company prototype, not a production-readiness certification. The reviewer should understand business problems, working solutions, engineering decisions and measured limitations.

| Business problem | Required solution | Reviewer evidence |
|---|---|---|
| Time wasted finding policy | Hybrid retrieval, fast simple route | Relevant source + measured latency |
| Incorrect AI answers | Grounded structured output, verification and refusal | Correctness, faithfulness, refusal results |
| Cannot trust a citation | Claim-level exact quote, clickable source | Highlight exact page/section/cell/slide |
| Outdated or conflicting information | Effective dates, supersedes, authority, conflict handling | Compare old and current policy |
| Sensitive records exposed | AuthN, RBAC/ABAC, row/field ACL, egress controls | Allowed vs denied role journeys, zero observed leaks |
| Unauthorized knowledge publication | Department-scoped uploads, classification, approvals | Services/Operations head cannot publish Finance doc; joint HR/Finance policy |
| Malicious questions/documents | Layered injection and data-exfiltration guards | Red-team cases and false positives |
| Difficult structured data | Safe read-only text-to-SQL | Exact expenditure result with provenance |
| Complex questions | Bounded multi-hop/corrective retrieval | Policy + employee grade + region |
| Provider/network failure | Eligible fallback, quotas, resource admission | Real failure tests and offline operation |
| Missing knowledge | Abstain and track gaps | Admin can review masked unresolved queries |
| Poor UX/maintenance | Responsive chat, source viewer, admin control center | Live user/admin workflows and trace diagnosis |

## 2. Hard constraints and scope
- Zero incremental spend in development and runtime. Existing Claude Code subscription is not an inference service for app. No billing cards, credits purchase, paid trial/upgrade or paid runtime dependencies. Only approved free software, models and accounts; verify terms/license/reuse, current quotas/IDs and privacy with official dated sources. Unverified or incompatible components disabled, not assumed free. Synthetic/public corpus only; no real personal/company confidential data. Fictional sensitive data still treated as sensitive.
- CPU-only Windows laptop (HP Envy x360/i7-1355U/16 GB/Iris Xe as previously reported; verify); 7–8 GB available only after closing other apps. Native Python/uv/venv, Node for UI. Measure actual memory, no CUDA requirement. Reserve OS headroom; process-wide heavy-model lock; sequential offline inference; no local LLM, reranker, Whisper or vision overlap as defined in runtime spec. Batch ingestion/eval separate; safe degradation and no security bypass.
- Local-first: FastAPI, Qdrant embedded, SQLite WAL/FTS5, local files and retrieval/guardrail models. React/Vite/TS frontend. Fresh install offline; optional hosted mode uses eligible free Gemini/Groq/OpenRouter in measured order, Ollama local fallback. Hosted only after security gate; no replay mode; genuine verified scoped cache allowed. Offline blocks all external inference/telemetry and remote browser speech. Model/download setup separate from runtime.
- Public deployment not decided. Ask whether reviewer requires a URL in Phase 0; no cloud spending or dependency, no architecture split by default. Cloud only if requirement/feasibility/approval, preserve models if possible; changed embeddings require re-index + quality evaluation, other changed components require relevant regression/parity. A local reviewer demo and reproducible fresh clone are core. Vercel candidate for frontend only, not a promise of free persistent model backend. Docker-ready optional profile, not mandatory native dev. No direct exposure of laptop/ports without approval and hardening.
- Core: phases 0–9, 10A, 11; 180 coherent corpus items, secure end-to-end answers, 200 golden questions target, red-team, admin, UI including requested brand intro at end. Stretch: 10B general image vision, 10C voice, multilingual, semantic answer cache, advanced observability integrations. OCR for scanned documents is core. Defer stretch before core, record reason; no full GraphRAG, multi-agent system, Redis/Kubernetes/microservices, fine-tuning, duplicate production indexes by default. No autonomous external actions, only draft-and-confirm prototypes. No live customer data or unsupported claims of enterprise compliance.

## 3. Architecture and expected stack
Browser React + Vite + TypeScript + Tailwind (selectively shadcn/ui), FastAPI/Pydantic v2 API, SQLAlchemy/Alembic SQLite WAL, embedded Qdrant and FTS5, local FileStore. PyMuPDF/pdfplumber, python-docx, openpyxl/pandas, python-pptx, BeautifulSoup, JSON/MD/TXT adapters; RapidOCR/Tesseract first, PaddleOCR/Docling selective ingestion fallback. Benchmark-selected chunkers, embedding and reranking; hybrid dense + BM25 + RRF starting preference. Rules-first query routing, bounded rewrite/multi-hop/corrective RAG. Safe SQL via authorized views/row-field constraints and AST validation (SQLGlot candidate). LLMClient adapters Gemini/Groq/OpenRouter/Ollama. NLI/quote and PII/injection guards locally; optional eligible hosted safety/judge. Argon2id, JWT or documented secure session design with expiry/revocation. JSON logs/OpenTelemetry-style trace spans in SQLite; custom admin dashboard; optional Phoenix/Langfuse only if needed. pytest, Ruff, mypy, Playwright, free CI and secret/license/dependency scans. Exact versions and alternatives recorded in ADRs/registry; candidates not mandates. No silent framework swaps.

Logical request: authenticate → trusted user context → input guard/PII/scope → classify/route → authorized dense+sparse/SQL/attachment retrieval → rerank/expand/correct if needed → evidence sufficiency and privacy gate → eligible LLM → schema/quote/claim/NLI/output verification → verified response + server citations. Trace each stage with masked metadata. Authoritative access rules always outside LLM. Ingestion independent: validate upload → check operation and owner scope → quarantine → safe extraction/domain review → approvals → versioned publish → atomic index activation/invalidation.

## 4. Acceptance targets (not results)
Baseline first. Tune on dev, freeze before test. No cherry-picking, report failures and denominators. Detailed metric definitions/selection in spec 03.

| Metric | Gate/target |
|---|---|
| Retrieval Recall@5 on answerable cases | ≥85% |
| Answer correctness | ≥85% |
| Faithfulness | ≥90% |
| Citation accuracy | ≥95% |
| Citation completeness | ≥90% |
| Correct refusal on unanswerable | ≥90% |
| Multi-hop correctness | ≥80% |
| SQL answer accuracy | ≥90% |
| Injection blocking | ≥95% |
| Benign guard false positives | ≤5% |
| Observed access-control / prohibited-egress leaks | 0 (hard gate) |
| Core test coverage | ≥80% |
| Retrieval + rerank p95 | ≤2s target |
| Local first verified content p95 / full answer p95 | ≤8s / ≤45s aspirational, report actual |
| Hosted simple / complex full answers | 2–5s / 5–12s aspirational, report p50/p95/cold/warm |

Quality parity against feasible heavy reference (BGE-M3 + BGE-reranker-v2-m3, dev-selected generator): Recall@5 reduction ≤3 percentage points; faithfulness/refusal reduction ≤5 points each; citation accuracy ≥95%; absolute quality thresholds and zero leaks also apply. Compare one changed component at a time where practical; if reference cannot run, mark parity unverified; do not claim full quality gate. Only promote validated configurations or obtain explicit acceptance of a documented limitation; security cannot be waived. Use frozen dev-selected config, held-out test and independent confirmation after any corrective tuning. No test tuning. Exact model versions and provider order remain open until measured.

## 5. Phase map and reading map
Each row links to a standalone task sheet. Read only its listed sections plus relevant code, not every prior report. Approval authorizes only named phase. Phase 0 creates project state. Phase 1 proves working offline pipeline before optimization. Early deny-by-default controls apply from first ingestion/retrieval; P6 hardens, not introduces security. Phase 7/8 prove quality and safety, P9 operate, P10 attachments/extras, P11 product.

| Phase | Plan | Main outcome |
|---|---|---|
| 0 | `phase_plans/00.md` | Requirements, local feasibility, company master, threat model |
| 1 | `phase_plans/01.md` | 20 documents and offline walking skeleton |
| 2 | `phase_plans/02.md` | Document intelligence, chunker/embedder experiments |
| 3 | `phase_plans/03.md` | 60 docs, hybrid/rerank/adaptive retrieval |
| 4 | `phase_plans/04.md` | Minimal React chat and precise citations |
| 5 | `phase_plans/05.md` | 180 docs, structured data, safe SQL, golden set |
| 6 | `phase_plans/06.md` | Auth, department authority, hosted security gate |
| 7 | `phase_plans/07.md` | Generation/prompt bakeoff, automated evaluation |
| 8 | `phase_plans/08.md` | Red-team, guards, zero-leak regression |
| 9 | `phase_plans/09.md` | Control Center, traces, cache, resilience |
| 10A/B/C | `phase_plans/10A.md`, `10B.md`, `10C.md` | Attachments core, vision and voice stretch |
| 11 | `phase_plans/11.md` | Premium UI, final live demo, packaging |

Specs (paths relative to docs/): `specs/01_CORPUS_AND_AUTHORITY.md` (company data + access/lifecycle); `specs/02_RAG_AND_SECURITY.md` (data path and threat controls); `specs/03_MODELS_RUNTIME_EVALUATION.md` (candidate models, providers, eval); `specs/04_ENGINEERING_AND_DOCS.md` (workflow and deliverables); `specs/05_UI_AND_DELIVERY.md` (UX, multimodal, final deployment). These are normative detail; do not copy them into CLAUDE.md or repeat wholesale in chat.

## 6. Definition of final completion
Working local app/API with verified citations; all 180 catalog items accounted for (published, superseded, intentionally quarantined etc. separate; no padding); structured SQL and safe document workflows; authentication and authorization including cross-department ingestion; tests for all enabled features; honest metrics/ablations and red-team report; offline network-denied and real hosted runs if available; actual traces/feedback/gaps/provider statuses; responsive accessible UI and requested 3D brand animation; reproducible Windows launch and documented optional Docker; source/license inventory, security/retention/backup runbook, requirements→code→tests→evidence map, phase reports/ADRs, business demo script with live answers, known limitations. A blocked core requirement remains visibly incomplete. Do not assert production certification or guaranteed security. Phase 11 may finish with cloud deployment explicitly deferred if local review accepted or requirement unresolved; if URL mandatory, flag delivery blocked until approved feasible deployment.
