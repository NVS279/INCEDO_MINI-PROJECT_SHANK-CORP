# Runbook (final, Phase 11B; the per-phase sections below remain valid)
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
| Run the app (P4) | 1) start Ollama (row above) 2) `python scripts/tasks.py ui-build` (once per UI change) 3) `python scripts/tasks.py run` → open http://127.0.0.1:8000 | Loopback only; pick a synthetic **dev persona** (not real sign-in). The API owns the embedded Qdrant store: do not run `ingest` while it is up. Stop with Ctrl+C, then stop Ollama |
| UI dev server | `npm --prefix frontend run dev` (with `tasks.py run` running) → http://127.0.0.1:5173 | Vite proxies `/api` to :8000 (same origin) |
| UI tests | `python scripts/tasks.py ui-test` (vitest) · live: `npm --prefix frontend run e2e` | e2e drives the real app in system Microsoft Edge; needs the app + Ollama running; ~50 s per project |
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


## Phase 6: accounts, sign-in, documents, hosted providers
- Seed demo accounts (synthetic): `python scripts/tasks.py accounts seed-demo` → passwords in
  `var/secrets/demo_credentials.local.txt` (git-ignored). Set one: `tasks.py accounts set-password SCE-0057`
  (hidden prompt; ends all that user's sessions). Disable/enable: `tasks.py accounts disable|enable EMP`.
- Locked out (5 bad passwords): wait 15 min, or an admin resets the password.
- Run offline (default): `python scripts/tasks.py run`. Hosted opt-in: `SHANK_PROFILE=hosted` before `run`
  (keys in `.env`: GEMINI_API_KEY, GROQ_API_KEY, OPENROUTER_API_KEY; a missing key just disables that provider).
- Verify providers with minimal calls: `python scripts/verify_providers.py list` / `smoke PROVIDER MODEL`.
- **If a billing account is ever linked to the Gemini/Groq project, or OpenRouter credits are bought:**
  set that provider `enabled: false` in `configs/profiles/hosted.yaml` (zero-cost rule) and record it.
- Quota warnings: audit action `provider_quota_warning`; usage table `provider_usage` in `var/shank.db`.
- Documents: sign in → Documents. Reviewers approve per department scope; retire/revoke from the API
  (`POST /api/documents/{id}/retire|revoke`). Publishing rebuilds the index inside the API process.
- Phase 6 closing used a TEMPORARY capped profile `hosted_p6close`; it has been deleted. Permanent
  limits stay in `configs/base.yaml`.
- Browser walkthrough by hand: `tasks.py run`, open http://127.0.0.1:8000, sign in with a demo
  account from `var/secrets/demo_credentials.local.txt` (never paste it anywhere else).

## Phase 9: performance profile, Control Center, resilience
- **Profile (dev questions only):** start Ollama, then `python scripts/profile_p9.py --label <name> [--cold]`
  (`SHANK_PROFILE=hosted` for the opt-in hosted path; each hosted run spends free-tier requests — keep it small).
  One-variable knobs: `--num-thread N`, `--max-evidence-tokens N`. Output: `docs/experiments/p9_perf/<label>_<mode>.json`.
  Compare latency only within one sitting (CPU contention from other apps shifts numbers).
- **Control Center:** sign in as a `system_admin` or `security_auditor` → header button "Control Center"
  (`GET /api/ops/metrics?hours=24`). Shows only API requests since migration 0005 (CLI/eval runs are not recorded).
  Data is masked: no user, question, answer or document. Every view is audited (`ops_metrics_view`).
- **Stop button:** the UI stops at once and nothing is stored. Server side, a local generation is aborted within one token once
  tokens flow; if Stop comes while Ollama is still reading the prompt, the model slot frees when reading ends (≤ ~60 s).
- **Resource messages:** "busy or low on resources" = heavy-model lock wait exceeded `resources.heavy_lock_timeout_s` or free RAM
  below the estimate + `min_free_ram_gb` reserve → close apps or retry. "free hosted quota is used up" = all hosted providers at
  their daily limit and the local model unavailable → start Ollama or wait for the UTC/Pacific reset. Confidential questions never
  go hosted, whatever is available.
- **Hosted quota:** each hosted call reserves (call + one retry, estimated tokens) atomically before sending and is
  settled to actual use afterwards; failed/cancelled calls keep the estimate. Usage is in the Control Center and `provider_usage`.
- **OCR confidence:** refreshed automatically after each publish/reindex in the API (new or changed scans only; audit
  `ocr_lowconf_refresh`). Full rebuild: `python scripts/ocr_confidence.py`; incremental: `--incremental`.

## Demo configuration for a 16 GB Windows laptop (Phase 11B, measured 18 Dec 2026)
Measured RAM: 15.7 GB total. With the Claude desktop app (≈4 GB), Chrome and WhatsApp open, free RAM was
**5.3 GB** and both 11A smoke questions were refused by admission ("Low memory"). After stopping an old API
process and closing other apps: **7.3 GB free**. The local answer path needs ≈3.6 GB (qwen2.5:3b, num_ctx 4096)
+ the 2.0 GB reserve `resources.min_free_ram_gb` (≈5.6 GB free needed before a local answer); the API with embedder, reranker and NLI loaded uses ≈1.3–2 GB.
Safe order:
1. Close browsers/IDEs/chat apps you do not need (keep one Edge window for the UI). Check: `python scripts/tasks.py resources`.
2. Make sure no old `tasks.py run` / `run_api.py` is still running (Task Manager → python.exe); only one API may own the store.
3. Start Ollama with one model slot (Git Bash, its own window):
   `OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_NUM_PARALLEL=1 OLLAMA_HOST=127.0.0.1:11434 ollama serve`
4. Start the API: hosted demo `SHANK_PROFILE=hosted python scripts/tasks.py run`, or fully offline `python scripts/tasks.py run`.
5. Open http://127.0.0.1:8000 in Edge; follow `docs/DEMO_GUIDE.md`. Ask one local (confidential) question first to warm the model.
6. Afterwards: Ctrl+C the API, then stop Ollama.
Hosted free quota resets at 05:30 IST (UTC midnight); configured daily caps: Groq 80 requests / 100k tokens, Gemini 50 / 200k.
Usage so far: Control Center, or table `provider_usage` in `var/shank.db`.

## Phase 10: attachments (branch `p10-multimodal`, ADR 0030)
- Switch: `attachments.enabled` in `configs/base.yaml` (off → no routes, no paperclip, pre-P10 path). Store `var/attachments.sqlite`
  (delete the file to wipe all attachments; 24 h retention purge runs at API start).
- Attachment answers are always local (CONFIDENTIAL): keep ≈5.6 GB free as for any local answer. Benchmark: `python scripts/bench_attachments.py`.
- Live check: `P10_RECEIPT=<png> npx --prefix frontend playwright test e2e/p10_attachments.spec.ts --project=desktop` (from `frontend/`).

## Troubleshooting (final)
| Symptom | Cause | Fix |
|---|---|---|
| "busy or low on resources" / Low memory | free RAM below model estimate + reserve | close apps, retry; never lower the reserve for a demo |
| "free hosted quota is used up" | daily cap reached on all hosted providers and local model unavailable | start Ollama, or wait for 05:30 IST |
| `Storage folder … already accessed` | a second process opened the embedded Qdrant store | stop the other API/eval process first |
| Answer refused although the document exists | no quote could be verified, or relevance below threshold (fail-closed by design) | rephrase more specifically; see citations of related answers |
| Login fails 5× | lockout 15 min | wait, or admin resets the password |
| UI blank after code change | stale build | `python scripts/tasks.py ui-build` |
