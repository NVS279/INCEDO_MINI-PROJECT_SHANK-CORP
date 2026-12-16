# Runbook (Phase 3 scope)
| Task | Command | Notes |
|---|---|---|
| Fresh setup | `python scripts/tasks.py setup` | Creates `.tools/` (uv) and `.venv` from `uv.lock`; no admin |
| All checks | `python scripts/tasks.py check` | ruff, mypy --strict, pytest+coverage |
| Resource report | `python scripts/tasks.py resources` | Writes `var/resource_report.json` |
| Storage probes | `python scripts/tasks.py probe-storage` | SQLite WAL/FTS5, Qdrant, Alembic up/down in a temp dir |
| Master data | `python scripts/tasks.py seed` | Regenerates + validates; hashes in `data/structured/generated/generation_manifest.json` |
| Validate only | `python scripts/tasks.py validate-data` | Fails if `corpus_plan.csv` is stale |
| Migrate app DB | `python scripts/tasks.py migrate` | Creates `var/shank.db` |
| Dependency audit | `python scripts/tasks.py audit` | pip-audit (needs network to PyPI/OSV advisory DBs) + licence report |
| LLM smoke | `python scripts/tasks.py bench-llm --model llama3 --est-ram-gb 5.5` | Needs `ollama serve` running and enough free RAM; close heavy apps first |

| Fetch local models | `python scripts/tasks.py fetch-models` | Only download step: BGE-small (~65 MB) + OCR recogniser (~9 MB) into `var/models/`; `--dry-run` prints targets |
| Start Ollama | `OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_QUEUE=8 OLLAMA_HOST=127.0.0.1:11434 ollama serve` (Git Bash) | Do **not** run `ollama list` first — it auto-starts the desktop app with default settings. Stop with Ctrl+C / Task Manager when done |
| Generate corpus | `python scripts/tasks.py corpus` | Writes `data/raw/` + `data/metadata.csv`; byte-deterministic |
| Ingest + index | `python scripts/tasks.py ingest` | Authorised scripted import (same checks as upload); report `var/reports/ingestion_<rev>.json`; re-run is idempotent |
| Ask (dev CLI) | `python scripts/tasks.py ask --as SCE-0057 "What is the L3 domestic per diem?"` | `--as-of YYYY-MM-DD`, `--show-evidence`, `--json`; needs Ollama running; ~15–40 s per answer on CPU |
| Retrieval eval | `python scripts/tasks.py eval` | exp_001 retrieval-only, no LLM, ~1 min |
| Fast / security / integration tests | `python scripts/tasks.py test-fast` · `test-security` · `test-integration` | Subsets for iteration; `test` (full + coverage + 15 slowest) and `check` before a gate |
| Rerankers | `python scripts/tasks.py fetch-models --rerankers` | Pinned in `configs/rerankers.yaml` (v2-m3 INT8 ~590 MB, MiniLM ~92 MB) |
| Serving latency | `python scripts/tasks.py bench-serving configs/experiments/serving_latency.yaml` | Balanced order, 60 s cool-downs; stop Ollama and close apps first (~30 min) |
| Prune old indexes | `python scripts/tasks.py cleanup [--workspaces] --apply` | Keeps active + 1 previous Qdrant collection and BM25 table; dry run without `--apply` |
| Full experiment | `python scripts/tasks.py experiment configs/experiments/exp_001.yaml --mode full` | ~25 min for 44 cases; keeps model loaded (`keep_alive 10m`) |

Troubleshooting: "file in use" on Windows → a SQLite/Qdrant handle was not closed (dispose engines);
`uv not found` → run `setup`; PowerShell blocked by AV → use `python` or `scripts\tasks.cmd`.
Secrets: put keys only in `.env` (git-ignored); providers stay disabled until Phase 6.
`ResourceUnavailable: no active index` → run `ingest`. Answers `unavailable` with
`IndexInconsistent` (BM25 rows ≠ vectors, e.g. an index built before Phase 3 had no BM25 table) →
re-run `ingest`: unchanged documents are not re-embedded, the missing BM25 table is rebuilt (hybrid
retrieval fails closed until then, by design). `embedding model … not in var/models` → run
`fetch-models`. Answer status `unavailable` → Ollama not running or admission lock refused (close apps).
