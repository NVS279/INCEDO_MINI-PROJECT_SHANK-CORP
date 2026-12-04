# Runbook (Phase 0 scope)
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

Troubleshooting: "file in use" on Windows → a SQLite/Qdrant handle was not closed (dispose engines);
`uv not found` → run `setup`; PowerShell blocked by AV → use `python` or `scripts\tasks.cmd`.
Secrets: put keys only in `.env` (git-ignored); providers stay disabled until Phase 6.
