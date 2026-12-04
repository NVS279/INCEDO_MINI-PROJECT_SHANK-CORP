# Changelog
## 0.0.1 — Phase 0 (2026-12-04)
- Project skeleton, uv lock, task runner, CI workflow definition.
- Config, errors, request IDs, classification, egress policy + guarded transport, LLM gateway contract,
  heavy-model lock, SQLite/Alembic/FTS5 + Qdrant probes.
- Company facts, authority model, policy registry, 500-employee generator, 180-item corpus plan, validators.
- Local LLM smoke: qwen2.5:3b-instruct pulled (Qwen Research License) and benchmarked twice (9/10); llama3 8B refused by admission lock (RAM).
- Fixed: benchmark RAM sampler missed Ollama's `llama-server.exe` child process.
- Fixed: "unclosed database" ResourceWarnings from qdrant-client local mode (safe opener; no local delete_collection) and a socket leak in a test; pytest now treats ResourceWarning as an error.
- OpenRouter status changed from blocked to pending re-verification (not permanently excluded).
- pytest upgraded 8.4.2 → 9.2.0 to fix advisory PYSEC-2026-1845 found by pip-audit.
