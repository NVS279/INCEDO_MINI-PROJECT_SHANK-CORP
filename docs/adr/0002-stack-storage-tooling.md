# ADR 0002 — Python stack, local storage and Windows-native tooling
Status: accepted (Phase 0) · Date: 2026-12-04 · Phase: 0

## Context
Need validated config, migrations, sparse (BM25) + dense search, all local and free, on Windows
where `make` is missing and PowerShell execution is blocked by endpoint security (360 Total
Security observed blocking PowerShell commands in this session).

## Alternatives
| Area | Selected | Alternatives considered |
|---|---|---|
| Relational + sparse search | SQLite (WAL) + FTS5 BM25 | PostgreSQL + pg_trgm/tsvector (needs a server); Elasticsearch/OpenSearch (heavy JVM, RAM) |
| Vector store | Qdrant embedded (`qdrant-client` local mode) | Chroma (less mature filtering); FAISS (no payload filters/persistence layer); Qdrant server (extra process) |
| ORM/migrations | SQLAlchemy 2 + Alembic | raw sqlite3 (no migrations); Django ORM (framework lock-in) |
| Config | YAML + Pydantic v2 (`extra=forbid`) + pydantic-settings for env secrets | Hydra (heavier); plain dict (no validation) |
| Env/deps | uv + `uv.lock`, uv installed project-locally in `.tools/` | pip + requirements.txt (no lock graph); Poetry/conda (slower, heavier) |
| Commands | `scripts/tasks.py` (Python) + thin Makefile/.cmd/.ps1 wrappers | Makefile only (no make on Windows); PowerShell only (blocked by AV) |

## Evidence (measured 2026-12-04, `tasks.py probe-storage`)
SQLite 3.45.3 journal_mode=wal; FTS5 BM25 returned the 2 relevant of 3 docs; Qdrant embedded
filtered search excluded a closer vector from another department (filter applied inside search);
Alembic upgrade/downgrade OK. Windows-specific bug found and fixed: Alembic engine must be disposed
or the SQLite file stays locked.

## Consequences
Single process owns embedded Qdrant (no concurrent writers) — acceptable for a prototype; noted for
Phase 9 resilience. Versions pinned in `uv.lock` (pydantic 2.14.4, SQLAlchemy 2.0.58, Alembic 1.20.1,
qdrant-client 1.20.0, httpx 0.29.0, psutil 7.2.2).

## How to change
Storage is behind `core/db.py` and (from Phase 1) an indexing interface; swapping Qdrant requires a
re-index + retrieval re-evaluation.

## Plain language
We picked databases that are just files on disk (no servers to install), and a Python command
runner so every command works on this Windows laptop.
