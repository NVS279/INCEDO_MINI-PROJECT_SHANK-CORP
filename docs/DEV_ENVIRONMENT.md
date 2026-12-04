# Development environment (measured, not assumed)

## Machine (measured 2026-12-04 via Python/psutil; PowerShell CIM query was blocked by 360 Total Security)
| Item | Value |
|---|---|
| OS | Windows 11 Home 10.0.26200 |
| CPU | Intel64 Family 6 Model 186 (13th-gen "Raptor Lake"), 10 physical / 12 logical cores — consistent with the reported i7-1355U; exact model string not readable without CIM |
| RAM | 15.72 GB total; **available 4.37 GB** (first reading) and **6.15 GB** (second), 61–72% used, swap 0.16 GB |
| Top RSS consumers at measurement | claude.exe 2.14 GB, svchost 1.71 GB, chrome 0.91 GB, MemCompression 0.71 GB |
| Disk | C: 476 GB, 197 GB free |
| GPU | Iris Xe (reported; not used — CPU-only by design) |

Implication: with the provisional 2 GB reserve, headroom for a model is ~2.4–4.2 GB right now.
An 8B Q4 model is **not safe** without closing apps; a 3B/4B Q4 model fits. Re-measure with
`python scripts/tasks.py resources` before every heavy job.

## Toolchain
| Tool | Version | Source |
|---|---|---|
| Python | 3.13.1 | user install (`requires-python >=3.12,<3.14`) |
| uv | 0.9.30 | **project-local** in `.tools/` (no system install) |
| Node | 24.21.0 (nvm) | for frontend from Phase 4 |
| Git | 2.48.1 | |
| Ollama | 0.40.19; started on demand (loopback, 1 model, 1 parallel) | local models: qwen2.5:3b-instruct, llama3, mxbai-embed-large |
| Tesseract | 5.5.0 | installed but **not used** (RapidOCR chosen, ADR 0007) |
| make | **missing** | use `python scripts/tasks.py` |

## Phase 1 measured resources (exp_001, Claude Desktop open)
Available RAM at start 6.99–7.12 GB; during full evaluation the minimum was 3.38 GB with the
answer model warm; Ollama process tree peaked at **3.58 GB** with ~2.4k-token prompts (vs 2.02 GB
in the Phase 0 smoke test at num_ctx 2048) → `generation.est_ram_gb` raised to 3.6. Ingestion
process RSS 0.22–0.57 GB; OCR of the two scans 8–12 s each.

## Setup (no admin rights)
```
python scripts/tasks.py setup     # .tools/ venv with uv, then uv sync --frozen into .venv
python scripts/tasks.py check     # ruff + mypy --strict + pytest with coverage
python scripts/tasks.py fetch-models   # BGE-small + OCR recogniser (~74 MB, the only download step)
```
Wrappers: `make <task>`, `scripts\tasks.cmd <task>`, `scripts\tasks.ps1 <task>` (the .ps1 may be
blocked by endpoint security; prefer `python` or `.cmd`).

## Endpoint security note
360 Total Security blocked PowerShell invocations made by the assistant (`Get-CimInstance` hardware
query, "Access is denied"). Nothing was disabled or bypassed; Python/cmd equivalents were used.
