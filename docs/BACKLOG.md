# Backlog / open items
- [x] 3B smoke run (qwen2.5:3b-instruct, 9/10). Provisional dev model chosen.
- [ ] **8B (llama3) smoke deferred**: refused by admission lock in Claude Desktop session (6.66 GB free < 7.30 GB needed). Re-run from Claude Code CLI with apps closed: `python scripts/tasks.py bench-llm --model llama3 --est-ram-gb 5.3`.
- [ ] Licence: Qwen2.5-3B is research/evaluation-only → include a permissively licensed small model in the Phase 7 bakeoff before any shipped default.
- [x] Ollama env var names verified (docs.ollama.com/faq, 2026-12-04).
- [ ] Read Groq services agreement + confirm free-plan limits; read Gemini per-model free quotas in AI Studio (needs account; user action).
- [ ] RAM reserve 2.0 GB kept (Phase 1 min available 3.50 GB with model warm, no paging observed); revisit in P9 load tests.
- [x] ResourceWarning root-caused to qdrant-client 1.20.0 local mode (unclosed `:memory:` probe; delete_collection leaves SQLite open → files undeletable on Windows). Workaround in `indexing/qdrant_local.py`; remove when upstream fixes.
- [x] Phase 1 index activation: new collection per revision + `app_meta.active_index` switch; no local delete_collection.
- [ ] Public URL decision deferred by user until core app is complete (DEPLOYMENT_DECISION.md).
- [ ] gitleaks runs only in CI (not installed locally); run once the repo has a remote or install a portable binary (approval needed).
- [ ] Re-verify hosted providers (Gemini quotas in AI Studio, Groq services agreement/free plan, OpenRouter credit requirement) in Phase 6; none permanently excluded.
- [x] Old Qdrant collections accumulate → `tasks.py cleanup [--workspaces] --apply` keeps active + 1 previous (P2; run with no client open).
- [ ] Parser timeouts + isolated worker process; optional ClamAV hook (P2/P10A).
- [x] OCR artefacts → Tesseract 5.5 default (measured WER 1.7–5.9 % vs 7–24 %; ADR 0010). Residual 1–4 glued words per scan.
- [ ] Answers often copy the quoted table row verbatim → prompt/answer-style experiment (P7).
- [ ] Answer latency ~15–80 s on CPU (prompt eval dominates; long dataset chunks) → reduce evidence tokens / top_k, reranker (P3), model bakeoff (P7).
- [x] External stand-ins replaced by 6 public-domain U.S. government pages with provenance (P2).
- [ ] Golden set is assistant-labelled and dev-only → human review + held-out set (P5).
- [ ] Let `generate_master_data.py` reuse `structured.master_data.write_master_csvs` (small duplication).
- [x] Fiscal year = date range (ADR 0012). Open: a FY that names a *plan* ("FY2026-27 strategic plan") still sets a range → harmless (plans are in force during it) but revisit with labelled cases (P3).
- [ ] Coverage 85% (P0 91%): add unit tests for `evaluation/runner.py`, `evaluation/golden.py`, real fastembed adapter (integration marker).
- [ ] Verify `py_rust_stemmers` licence (metadata UNKNOWN; fastembed transitive dependency).
- [ ] Answer duplication (same claim twice) and run-to-run instability of the 3B model on CPU (P1-008) → P7.
- [x] RAM estimate for the answer model measured (3.58 GB peak at 2.4k-token prompts); `est_ram_gb` 3.6; admission counts warm model via measured RSS.
- [ ] **Larger-corpus re-evaluation (Phase 5 item 5)**: semantic, parent-child, fixed_256 chunkers and BGE-base, BGE-M3, Nomic embedders are *not selected on current development corpus; pending larger-corpus re-evaluation*. Implementations, models and results preserved (exp_003–008). Phase 7 validates on frozen held-out data.
- [x] (P4: API process holds the client via `api/server.py`; ingestion-through-API still P6) Serving retriever must hold one Qdrant client (`keep_open`) in the Phase 4 API process; embedded Qdrant's exclusive lock then blocks out-of-process ingestion → ingest through the API process or pause/resume (P4/P6).
- [ ] Per-query store open cost (~50–500 ms, grows with number of collections) remains for CLI `ask` (default `keep_open=False`).
- [ ] Latency of identical configurations varies 15–34 ms p50 between runs on this laptop → compare latency only within one run; repeat runs for final numbers (P9).
- [ ] bge-m3 measured only as the INT8 Xenova dense export; parity with FP32 BGE-M3 (and its sparse head for hybrid) unverified (P3 hybrid).
- [ ] Parent expansion (`retrieval/parent.py`) implemented and tested but not wired: parent-child chunking was not selected. Wire only if a later phase selects it.
- [ ] Dev set: acl (2 ranked), ocr (1) and external (3) categories too small for per-category conclusions → add cases in P3/P5 (never tune on test).
- [ ] Tesseract is a system binary outside `uv.lock`; document install in RUNBOOK and check version at start-up (done per document) (P10).
- [x] **OCR mojibake** (P3): Tesseract TSV decoded with the Windows code page ("°" → "Â°") in 4 scans → `encoding="utf-8"`, `ocr-2.2`, re-ingested; experiment workspaces now keyed on parser version (exp_016 finding).
- [ ] **Multi-hop answers (gate criterion not met)**: best 7/12 even with every hop retrieved (exp_018). Bottleneck = 3B generator merging facts from two sources into one claim with one citation, or paraphrasing quotes. Candidates: per-part generation, claim splitting before verification, larger model bakeoff (P7). Retrieval side: adaptive decomposition lifts all-hops@5 8/12 → 11/12 but costs p95 ~5 s and hurts answers without part listing (exp_017/018).
- [ ] **Unanswerable distractors** (P3-052): authorized document with a near-miss value (Sev1 "6 hours" for a Sev3 question) is answered instead of refused → claim–question entity match / NLI check (P5).
- [ ] Model occasionally copies the prompt's `"..."` quote placeholder (1–2 per run; caught by verification) → replace with a non-copyable schema description (P7 prompt work).
- [ ] In-run retrieval p95 (2.0–2.5 s with the LLM resident) exceeds the idle balanced benchmark (1.78 s) → final serving p95 measured in P9 load tests; MiniLM pool 10 (p95 0.71 s) is the measured fallback.
- [ ] **Claims that are questions** (exp_019 P3-025): with `list_parts` the 3B model can echo a listed sub-question as the claim text while citing a verified quote → deterministic check that a claim is not an interrogative / not a copy of a sub-question (P5 verification).

## Phase 3 deferrals (Phase 3 APPROVED WITH DEFERRALS, 2026-12-16; V4.1 amendment)
Targets unchanged; each stays **unmet** until re-measured. Owner phase in brackets.
| ID | Issue (measured, exp_019 / exp_017) | Diagnosis | Owner | Acceptance |
|---|---|---|---|---|
| D3-1 | Answer correctness 77.5 % (93/120) < 85 % | 3B generator paraphrases/merges claims; verification correctly drops them | P7 (generator + prompt), P11 final | unmet |
| D3-2 | Multi-hop correctness 50 % (6/12) < 80 % | multi-source claims merged into one citation; some hops missing | P7 (per-part generation), P5 (missing-hop retrieval investigation) | unmet |
| D3-3 | Refusal accuracy 87.5 % (21/24) < 90 % | near-miss distractor answered (P3-052); relevance threshold | P7 (claim–question entity/NLI check), P8 | unmet |
| D3-4 | Retrieval+rerank p95 1.78 s idle, up to 2.77 s under contention (target ≤ 2 s) | reranker CPU contention with resident LLM | P9 (load test; MiniLM pool 10 fallback 0.71 s) | provisional |
| D3-5 | Missing evidence in some multi-hop cases (all-hops@5 8/12) | single-query retrieval; adaptive costs p95 ~5 s | P5 investigation; P7 selective adaptive reassessment | unmet |
| D3-6 | Generator failures despite complete evidence | 3B capacity, quote copying, sub-question echo (P3-025) | P7 (bakeoff, prompts, claim-form check) | unmet |
| D3-7 | Final retrieval config unvalidated on expanded corpus | 63-doc dev corpus only | P5 regression (comparable vs new populations), P7 held-out | unverified |

## Phase 4 follow-ups
- [ ] Cancel cannot interrupt an in-flight Ollama generation (lock held ~30–60 s); abort the HTTP call to Ollama on cancel (P9 resilience).
- [ ] Dev sessions in memory and no login rate limit → replaced by real auth/sessions/rate limits (P6).
- [ ] Scanned PDFs and partially quoted table rows get approximate (block) highlights; OCR word boxes would allow exact (P10B/optional).
- [ ] `StarletteDeprecationWarning` (TestClient on httpx) — switch when FastAPI's TestClient moves (no runtime impact).
- [ ] Reviewer screenshots: capture from the real app in P11 (Playwright `screenshot`), none committed in P4.
- [ ] Rate limiting / request-size middleware beyond Pydantic limits (P6/P8).

## Phase 4 deferrals (Phase 4 APPROVED WITH MINOR DEFERRALS, 2026-12-16)
| Item | Owner | Status |
|---|---|---|
| Reusable table citation (spreadsheet cells/headers highlighted + SQL result/provenance), Excel + PowerPoint citation correctness/authz tests | P5 | open |
| Real authentication + session management; rate limiting; replace dev personas | P6 | open |
| In-flight inference cancellation / safe resource release; automated browser test of Stop; citation-view audit events; queue management + resilience | P9 | open |
| PowerPoint visual slide previews; live citation-viewer smoke tests (Word/HTML/Excel/PowerPoint); live Ollama-unavailable + partly-verified tests; final screenshots/demo capture; premium styling | P11 | open |
Approximate highlights (scans, partially quoted table rows) are acceptable when clearly labelled and the cited evidence is accurate.
