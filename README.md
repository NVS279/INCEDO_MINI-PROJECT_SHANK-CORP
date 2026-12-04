# SHANK CORP Knowledge Assistant (fictional company, local-first GenAI RAG prototype)

Internship prototype: an enterprise knowledge assistant over a **synthetic** company corpus with
retrieval-augmented generation, verified citations, access control, guardrails and evaluation.
All company data is fictional (`shankcorp.example`). Zero incremental cost; offline by default.

**Status:** Phase 0 (foundation). See `docs/PROJECT_STATE.md` for current state and
`docs/PROJECT_STRUCTURE.md` for the code map.

## Quick start (Windows, no admin rights needed)
```
python scripts/tasks.py setup        # project-local uv + .venv from uv.lock
python scripts/tasks.py check        # lint + typecheck + tests
python scripts/tasks.py resources    # measured RAM/disk/CPU/tool report
python scripts/tasks.py seed         # deterministic company master data + validation
```
`make <target>` (if make is installed), `scripts\tasks.cmd <target>` and `scripts\tasks.ps1 <target>`
are thin wrappers over the same Python task runner. Full command list: `python scripts/tasks.py --help`.
