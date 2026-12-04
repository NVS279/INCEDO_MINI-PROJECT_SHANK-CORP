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
  experiments/, prompts/                      (Phase 2 / Phase 1+) versioned experiment + prompt configs
src/shank_assistant/                          the Python package (one sub-package per responsibility)
  core/          config, errors, request IDs, classification, resources (lock), DB engine, plugin registry
  guardrails/    egress policy (P0); input/output/PII/injection guards (P6/P8)
  generation/    LLM gateway contract (P0); Ollama/hosted adapters, prompts, verification (P1+)
  structured/    canonical schemas, deterministic master-data + corpus-plan generator, validators; safe SQL (P5)
  indexing/      storage probes (P0); FTS5 + Qdrant indexes (P1)
  migrations/    Alembic env + versions
  (later)        ingestion/, chunking/, embeddings/, retrieval/, reranking/, auth/, attachments/,
                 multimodal/, observability/, evaluation/, api/  — created only when their phase starts
frontend/        React + Vite + TS (Phase 4)
data/
  facts.yaml, glossary.yaml, authority.yaml, policy_registry.yaml   business rules + authority (source of truth)
  company_bible.md, intentional_traps.md                              narrative + designed difficulty
  corpus_plan_spec.yaml -> corpus_plan.csv                            180-item plan (spec -> generated, committed)
  structured/generated/                                               generated canonical tables (git-ignored)
  eval/                                                               evaluation inputs (smoke prompts now)
  raw/, templates/                                                    corpus documents/templates (P1+)
scripts/          tasks.py (all commands), check_resources, probe_storage, generate/validate master data, benchmark_local_llm
tests/            unit/, integration/, security/ (+ eval/, e2e/ later); conftest blocks non-loopback network
docs/             PROJECT_STATE (start here), specs/, phase_plans/, adr/, phases/, living docs, generated/
var/              runtime state: DBs, Qdrant, locks, reports, benchmarks (git-ignored)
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
| Egress rules | `src/shank_assistant/guardrails/egress.py` (+ `tests/security/`) |
| Heavy-model admission | `src/shank_assistant/core/resources.py` |
| Add a command | `scripts/tasks.py` `TASKS` dict |
| DB schema | new Alembic revision in `src/shank_assistant/migrations/versions/` |
