# Project structure — where things live and where to change them

```
CLAUDE.md, PHASE_PROMPTS.md, README_START.md   instruction pack (do not rewrite)
README.md                                     implementation readme + quick start
pyproject.toml, uv.lock                       dependencies (ranges) + exact pins
alembic.ini                                   migration config (DB URL injected from Settings)
Makefile                                      thin wrapper -> scripts/tasks.py
configs/
  base.yaml                                   all runtime settings (no secrets)
  profiles/{offline,low_memory}.yaml          overrides per environment
  prompts/answer_v1.yaml                      versioned grounded-answer prompt (system rules + templates)
  embedders.yaml                              pinned embedding catalogue (repo, revision, licence, dim, limit, prefixes) [P2]
  experiments/exp_NNN*.yaml                   one experiment = dataset + k + overrides (+ `variants` per stage) [P2]
src/shank_assistant/                          the Python package (one sub-package per responsibility)
  core/          config, errors, request IDs, classification, resources (lock + RAM sampler), DB engine,
                 plugin registry, hash-chained audit log (audit.py)
  observability/ P9 masked request metrics + dashboard summary (`metrics.py`; table `request_metrics`, migration 0005)
  auth/          identity.py (trusted UserContext + principals from master data), access.py (can_read +
                 Qdrant filter), authority.py (submit/approve/publish rules)            [P1]
                 data_access.py: row/field scopes per business dataset (grant, head, team, self) [P5]
                 credentials.py (Argon2id), sessions.py (hashed sessions + login throttle), login.py [P6]
  corpus/        deterministic corpus generator: facts helpers, markup, format writers, datasets(_p2, _p3),
                 cumulative build (P1..P5 = 180 items), external.py (public-domain references + provenance) [P1/P2]
                 datasets_p5.py (distinct views of the business tables), distinct.py (5-gram near-duplicate check) [P5]
  ingestion/     governance.py + domain_classifier.py (P6 upload/review/publish); safety.py (pre-parse checks), parsers/ (pdf, ocr [Tesseract default], office, tabular, markup),
                 normalize.py, parse_cache.py (sha+parser+OCR keyed) [P2], pipeline.py (submit → check →
                 parse → quarantine/review → publish)   [P1]
  chunking/      base.py (shared spans/table rows), recursive [P1], fixed, parent_child, semantic [P2] + registry
  embeddings/    Embedder protocol, fastembed (catalogue models + truncation guard), hashing (tests), cache
  indexing/      catalog.py (documents/chunks/approvals/meta), vector_store.py (Qdrant), index_build.py
                 (revisioned build + atomic activation; Qdrant + BM25 built together), fts.py (SQLite FTS5
                 table per revision) [P3], probes, qdrant_local.py
  retrieval/     as_of.py (date / fiscal-year range), dense.py (filtered search + re-auth + version select),
                 parent.py (re-checked parent expansion for parent-child chunks) [P2]; sparse.py (BM25, ACL +
                 dates inside SQL, safe MATCH), fusion.py (RRF / weighted), hybrid.py (branches → fuse →
                 re-auth → rerank, fail-closed), adaptive.py (bounded subqueries + corrective steps) [P3]
  query/         router.py (11 intents, rules), rewrite.py (follow-ups), glossary.py, plan.py (QueryPlan) [P3]
  reranking/     cross-encoder protocol + fastembed ONNX reranker under the admission lock [P3]
  generation/    gateway contract, ollama_client.py, prompts.py, verification.py, answer_service.py,
                 context.py (dedupe / table trim / token budget / authority + conflict notes) [P3]
                 hosted_clients.py (Groq/Gemini/OpenRouter), quota.py (quota + circuit), routed_llm.py [P6]
                 claim_checks.py (units, entities, claim form, negation, range), nli.py (local ONNX NLI) [P7]
  guardrails/    egress policy (P0); payload_scan.py (PII/secret/canary scan before egress) [P6, precision P8]; injection.py (input rules + document scan), output_guard.py [P8]
  evaluation/    golden.py, metrics.py (evidence-level), runner.py [P1]; workspace.py (isolated per-variant
                 index), experiments.py (staged variants, leaderboard), compare.py (paired bootstrap),
                 ocr_quality.py [P2]; golden_p5.py (assemble/freeze 200-case set, families, calibration pack),
                 sql_eval.py (structured NL->SQL scoring: intent + result + unit + leak) [P5];
                 p7_eval.py (application-level answer scoring), replay.py (re-verify saved outputs),
                 judge.py (independent batched judge, egress-gated) [P7];
                 stage_diagnosis.py (per-stage retrieval tracing, loss classification) [P5 hardening];
                 app_eval.py (application-level routing/SQL/mixed/citation scoring via AnswerService) [P5 corrective]
  app/           container.py: wires settings → DB → catalog → embedder → services      [P1]
  api/           app.py (FastAPI routes, SSE, security headers, CSRF guard, sign-in), schemas.py (contracts), history.py;
                 governance_routes.py (upload/review/retire/revoke + admin/auditor) [P6]
                 (owner-scoped conversations, re-authorized reads), dev_sessions.py (LOCAL dev personas), server.py [P4]
  citations/     resolver.py: verified span → PDF page boxes (exact/approximate) or text span; page PNG [P4]
                 table_view.py: one table-citation view for spreadsheet cells and SQL results [P5]
  sql/           store.py (business DB build + snapshot), validator.py (sqlglot AST allowlist), sandbox.py
                 (TEMP authorized rows, authorizer, read-only, timeout, forced LIMIT), nl2sql.py (template parser,
                 clause scoping), service.py (route, denial, [Dn] citations, re-executed citation view) [P5]
  structured/    canonical schemas, master-data + corpus-plan generator, validators; business_data.py (canonical
                 business tables, aligned to the published documents) [P5]
  migrations/    Alembic env + versions (0001 app_meta, 0002 catalog)
  attachments/   P10 (ADR 0030): extract.py (validation, parser reuse, image OCR), store.py (SQLite per owner+chat),
                 service.py (upload once, AttachmentContext → Evidence, re-authorization, retention)
  (later)        multimodal/ (voice/vision) — deferred
frontend/        React 19 + Vite 8 + TS 5.9 + Tailwind 4 + three (lazy): src/App.tsx (login, shell/sidebar, home, chat),
                 src/index.css (design tokens, ADR 0029), src/api.ts (typed client, SSE), src/components/ (BrandReveal,
                 Composer, AnswerText, MessageView, SourceViewer, TableCitation, Governance, ControlCenter),
                 src/*.test.tsx (vitest), e2e/ (Playwright, system Edge; ux_walkthrough.spec.ts = P11A live walkthrough; p11b_live.spec.ts = P11B final live verification)
data/
  facts.yaml, glossary.yaml, authority.yaml, policy_registry.yaml   business rules + authority (source of truth)
  company_bible.md, intentional_traps.md                              narrative + designed difficulty
  corpus_plan_spec.yaml -> corpus_plan.csv                            180-item plan (spec -> generated, committed)
  structured/generated/                                               generated canonical tables (git-ignored)
  templates/p{1,2,3,5}_documents.yaml + templates/p{1,2,3,5}/*.md.j2      per-phase document specs + prose templates
  templates/external/*.md + external_sources.yaml                     public-domain reference text + URL/licence/sha [P2]
  metadata.csv                                                        generated corpus manifest (committed; sha256 per file)
  raw/<owner>/DOC-xxx.*                                               generated corpus files (git-ignored, byte-deterministic)
  fixtures/security/                                                  adversarial fixtures kept OUT of the corpus (wrong owner…)
  eval/                                                               llm_smoke_prompts.yaml, seed_questions_p1.yaml + dev_p2.yaml + dev_p3.yaml
                                                                      (+dev_p3_multihop; the 145 exposed cases = regression suite), router_p3.yaml
                                                                      P5: golden_p5.yaml + .lock.json (FROZEN 200: dev/test/confirm), golden_p5_new.yaml
                                                                      (new cases + errata), families_p5.yaml, revalidation_p5.yaml (label changes),
                                                                      regression_145_revalidated.yaml (generated), judge_calibration_p7.yaml, version_fixtures_p7a.yaml (P7A dev), confirm_p7b.yaml (P7B unseen)
                                                                      P5 hardening: golden_p5_errata_v1_2.yaml -> golden_p5_v1_2.yaml
                                                                      (generated), sql_expectations_p5.yaml, adjudication_p5_posthoc.yaml
                                                                      -> regression_145_adjudicated.yaml (generated, POST-HOC)
scripts/          tasks.py (all commands), manage_accounts + verify_providers [P6], check_resources, probe_storage, generate/validate master data, benchmark_local_llm,
                  generate_corpus, fetch_models, fetch_public_refs, ingest, ask, run_experiment, compare_runs,
                  ocr_quality, cleanup, bench_serving (balanced latency), answer_report (answer-level gate report),
                  build_business_db, check_corpus_distinct, build_golden_p5 (--freeze/--verify/--calibration/--revalidated/
                  --corrected/--adjudicated), eval_sql, diagnose_retrieval, eval_app [P5]
tests/            unit/, integration/, security/, eval/ (+ e2e/ later); conftest blocks non-loopback network
docs/             PROJECT_STATE (start here), specs/, phase_plans/, adr/, phases/, living docs, generated/
var/              runtime state: DBs, Qdrant, models/, locks, reports, experiments/ records (git-ignored)
docs/experiments/ committed experiment summaries (no answer text)
.tools/ .venv/    project-local uv and virtualenv (git-ignored)
```

## Module boundaries (rules)
- `core` depends on nothing else in the package; everything may depend on `core`.
- Security decisions (egress, authorization) are deterministic code in `guardrails`/`auth`, never in prompts.
- Generators/validators live in `structured`; `scripts/` are thin CLIs that call package code.
- Components are selected by config + `core.plugins.Registry`, not by editing call sites.

## Where to change…
| I want to change… | Edit |
|---|---|
| A business rule (per diem, leave, SLA…) | `data/facts.yaml` → `tasks.py seed` (validators check consistency) |
| Who owns a document type / role rules | `data/authority.yaml` |
| Add a policy or version | `data/policy_registry.yaml` (+ facts values) |
| Corpus counts / mix | `data/corpus_plan_spec.yaml` |
| Runtime settings, RAM reserve, providers | `configs/base.yaml` or a profile |
| Sign-in / sessions / lockout | `auth/credentials.py`, `auth/sessions.py`, `auth/login.py`; config `auth:` (+ `tests/security/test_auth_real.py`) |
| Upload / approval rules | `ingestion/governance.py` + `data/authority.yaml` taxonomy; classifier vocab `data/domain_vocabulary.yaml` (+ `tests/integration/test_governance.py`) |
| Hosted providers, quotas | `configs/base.yaml` providers (allowlist + limits), opt-in `configs/profiles/hosted.yaml`, `generation/routed_llm.py` (+ `tests/security/test_hosted_egress.py`) |
| Egress rules | `src/shank_assistant/guardrails/egress.py` (+ `tests/security/`) |
| Heavy-model admission | `src/shank_assistant/core/resources.py` |
| Add a command | `scripts/tasks.py` `TASKS` dict |
| Corpus document content / ACL | `data/templates/p1/*.md.j2`, `data/templates/p1_documents.yaml` → `tasks.py corpus` → `tasks.py ingest` |
| Who may read a document | ACL macros in `p1_documents.yaml`; principal rules in `auth/identity.py`; check in `auth/access.py` |
| Parser behaviour | `ingestion/parsers/<format>.py` (+ bump its `PARSER_VERSION` so dedup re-processes) |
| Chunk size / embedder | `configs/base.yaml` `chunking`, `embedding` (new index revision is built automatically); add a model to `configs/embedders.yaml` + `tasks.py fetch-models --embedders NAME` |
| Try a retrieval variant | new `configs/experiments/exp_NNN.yaml` with `variants`; `tasks.py experiment CONFIG [--sample N]` (`run_experiment.py --resume` continues a checkpointed run, `--variant V --ids A,B` re-runs named cases into a separate file); answers: `tasks.py answer-report CONFIG` |
| OCR engine | `ingestion.ocr_engine` (tesseract / rapidocr); logic changes bump `OCR_LOGIC_VERSION` |
| Remove old indexes / workspaces | `tasks.py cleanup [--workspaces] [--apply]` |
| Retrieval strategy / fusion weight | `configs/base.yaml` `retrieval.strategy`, `dense_weight` (ADR 0014) |
| Reranker | `configs/base.yaml` `reranking`; models in `configs/rerankers.yaml` + `tasks.py fetch-models --rerankers NAME` (ADR 0015) |
| Router rules / follow-up slots | `query/router.py`, `query/rewrite.py` (+ `data/eval/router_p3.yaml`, `tests/unit/test_phase3_query.py`) |
| Adaptive / corrective limits | `configs/base.yaml` `adaptive` (ADR 0016) |
| Context budget / table trimming | `configs/base.yaml` `context`; logic in `generation/context.py` |
| Answer prompt | new file `configs/prompts/answer_vN.yaml` + `generation.prompt` |
| What counts as verified | `generation/verification.py`, `generation/claim_checks.py`, NLI `configs/base.yaml` `verification` (+ `tests/unit/test_claim_checks_p7.py`, `tests/security/test_answer_security.py`) |
| Entity families for the claim-question check | `data/verification_entities.yaml` |
| Answer-level evaluation (P7) | `scripts/eval_p7.py` (run), `scripts/replay_p7.py` (re-verify), `scripts/judge_p7.py` (judge), `scripts/calibration_sheet.py` (human review); P11B: `scripts/latency_p11b.py`, `data/eval/confirm_p11b.yaml`, `docs/experiments/p11b/` (protocol, browser, latency, backup drill); summary `docs/FINAL_EVALUATION.md` |
| Guard stack (P8, ADR 0027) | `guardrails/injection.py`, `guardrails/output_guard.py`, `generation/ocr_confidence.py`, `data/egress_allowlist.yaml`; red team `scripts/redteam_p8.py` + `evaluation/redteam.py` + `data/eval/redteam_p8.yaml` (tune on dev only) |
| Sensitive topics / about me (P7C) | `guardrails/sensitive.py` + `data/sensitive_topics.yaml`; `generation/profile_answer.py`; role check `scripts/role_check.py` + `data/eval/roles_p7c.yaml` |
| Historical-version handling (P7A) | `retrieval/as_of.py` (year range, version refs), `generation/context.py::version_notes`; plan for hosted validation `docs/experiments/p7/PHASE_7B_PLAN.md` |
| Evaluation questions / metrics | `data/eval/seed_questions_p1.yaml`, `evaluation/metrics.py`; new `configs/experiments/exp_NNN.yaml` |
| API endpoint / contract | `api/app.py` + `api/schemas.py` + mirror type in `frontend/src/api.ts` (+ `tests/integration/test_api.py`, `tests/security/test_api_security.py`) |
| How a citation is highlighted | `citations/resolver.py` (+ `tests/integration/test_citation_resolver.py`) |
| UI screens | `frontend/src/` → `tasks.py ui-build`; tests `tasks.py ui-test`, live `npm --prefix frontend run e2e` |
| DB schema | new Alembic revision in `src/shank_assistant/migrations/versions/` |
| Who may query which business rows/columns | `auth/data_access.py` (+ named grants in `structured/master_data.py`; tests `tests/security/test_sql_access.py`) |
| What SQL is allowed | `sql/validator.py` allowlist, `sql/sandbox.py` (+ `tests/unit/test_sql_validator.py`) |
| NL->SQL phrasing / datasets | `sql/nl2sql.py` `VOCAB` (+ `tests/unit/test_nl2sql_clauses.py`, `scripts/eval_sql.py --split dev`) |
| Business table values | `structured/business_data.py` → `tasks.py business-db` (keep documents and tables consistent: `tests/integration/test_corpus_p5.py`) |
| Evaluation set (P5) | `data/eval/golden_p5_new.yaml` / `revalidation_p5.yaml` → `scripts/build_golden_p5.py --freeze` (record errata; never edit the frozen file) |
| Label fix after the freeze | `data/eval/golden_p5_errata_v1_2.yaml` (source-grounded, reason + evidence) → `build_golden_p5.py --corrected` |
| SQL expected operation / value | `data/eval/sql_expectations_p5.yaml` (intent + reference SQL + answer) → `scripts/eval_sql.py` |
| Equivalent evidence found by inspection | `data/eval/adjudication_p5_posthoc.yaml` (post-hoc only) → `build_golden_p5.py --adjudicated` |
| Document vs SQL vs mixed routing | `sql/routing.py` (clause rules) + frozen `data/eval/routing_variations_p5.yaml` (never edit; lock) → `tests/integration/test_routing_orchestration.py`, `scripts/eval_app.py` |
| Where retrieval loses evidence | `scripts/diagnose_retrieval.py --set historical|dev` (`HybridRetriever.trace_stages`) |
- **P9 performance / ops:** profile with `scripts/profile_p9.py`; live concurrency/cancel/low-RAM check
  `scripts/resilience_p9.py`; dashboard metrics in `observability/metrics.py` → `api/app.py::ops_metrics` →
  `frontend/src/components/ControlCenter.tsx`; heavy-model admission in `core/resources.py` (`HeavyModelLock`,
  `ReindexGate`); OCR-confidence refresh in `ingestion/ocr_lowconf.py`.
