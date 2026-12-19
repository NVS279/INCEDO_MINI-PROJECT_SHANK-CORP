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
- [x] Golden set is assistant-labelled and dev-only → frozen 200-case set with held-out test/confirm (P5, F5.4). Human review of the 40-case calibration pack is a P7 user action.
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
- [x] **Unanswerable distractors** (P3-052) → P7 entity-alignment check + NLI (ADR 0024; fixture `test_correct_value_wrong_entity_fails`). Original note: authorized document with a near-miss value (Sev1 "6 hours" for a Sev3 question) is answered instead of refused → claim–question entity match / NLI check (moved P5 → P7: not in the P5 instruction scope).
- [x] Model occasionally copies the prompt's `"..."` quote placeholder → P7: `answer_v3` uses a non-copyable `<...>` schema description + one bounded quote repair (`generation.quote_repair`, ADR 0024; measured in docs/experiments/p7/README.md).
- [ ] In-run retrieval p95 (2.0–2.5 s with the LLM resident) exceeds the idle balanced benchmark (1.78 s) → final serving p95 measured in P9 load tests; MiniLM pool 10 (p95 0.71 s) is the measured fallback.
- [x] **Claims that are questions** (exp_019 P3-025) → P7 claim-form check (`claim_checks.claim_form_problem`, negative fixtures). Original note: with `list_parts` the 3B model can echo a listed sub-question as the claim text while citing a verified quote → deterministic check that a claim is not an interrogative / not a copy of a sub-question (moved P5 → P7).

## Phase 3 deferrals (Phase 3 APPROVED WITH DEFERRALS, 2026-12-16; V4.1 amendment)
Targets unchanged; each stays **unmet** until re-measured. Owner phase in brackets.
| ID | Issue (measured, exp_019 / exp_017) | Diagnosis | Owner | Acceptance |
|---|---|---|---|---|
| D3-1 | Answer correctness 77.5 % (93/120) < 85 % | 3B generator paraphrases/merges claims; verification correctly drops them | P7 (generator + prompt), P11 final | unmet |
| D3-2 | Multi-hop correctness 50 % (6/12) < 80 % | multi-source claims merged into one citation; some hops missing | P7 (per-part generation) | unmet; P5 investigation done (ADR 0020): missing hops = one document crowding the 5-item pool + restating documents |
| D3-3 | Refusal accuracy 87.5 % (21/24) < 90 % | near-miss distractor answered (P3-052); relevance threshold | P7 (claim–question entity/NLI check), P8 | unmet |
| D3-4 | Retrieval+rerank p95 1.78 s idle (P3) → **2.25 s on the 180-item index** (P5 balanced benchmark; target ≤ 2 s) | reranker cost grows with corpus; CPU contention | P9 (load test; MiniLM pool 10 0.81 s but MRR −0.079 sig.) | unmet |
| D3-5 | Missing evidence in some multi-hop cases (P5: comparable 3/11, dev 7/16, held-out 11/12) | 5-item pool crowded by one document; cap 2 and adaptive both fix part of it but cost R@5 (cap) or p95 5.1 s (adaptive) | P7 selective reassessment (e.g. cap only for multi-part plans) | unmet |
| D3-6 | Generator failures despite complete evidence | 3B capacity, quote copying, sub-question echo (P3-025) | P7 (bakeoff, prompts, claim-form check) | unmet |
| D3-7 | Final retrieval config unvalidated on expanded corpus | 63-doc dev corpus only | P5 regression done: historical R@5 0.958 → 0.917; held-out R@5 0.956 (≥ 0.85) | measured (regression reported, target met on held-out) |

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
| Reusable table citation (spreadsheet cells/headers highlighted + SQL result/provenance), Excel + PowerPoint citation correctness/authz tests | P5 | done (F5.2, `test_table_citations.py`) |
| Real authentication + session management; rate limiting; replace dev personas | P6 | open |
| In-flight inference cancellation / safe resource release; automated browser test of Stop; citation-view audit events; queue management + resilience | P9 | open |
| PowerPoint visual slide previews; live citation-viewer smoke tests (Word/HTML/Excel/PowerPoint); live Ollama-unavailable + partly-verified tests; final screenshots/demo capture; premium styling | P11 | open |
Approximate highlights (scans, partially quoted table rows) are acceptable when clearly labelled and the cited evidence is accurate.

## Phase 5 findings (2026-12-17)
- [x] **NL→SQL superlatives** (G5-T030 count vs amount; also G5-D015 'headcount' parsed as a list): fixed in the hardening pass on DEV fixtures where count and amount leaders differ (`tests/unit/test_sql_scoring.py`); SQL scoring is now structured (`sql_expectations_p5.yaml`). Under correct scoring the original parser was dev 20/21, test 10/11; hardened 21/21, 11/11, 3/3. T030's test result is not independent (the defect was first seen on it).
- [x] **Equivalent evidence not in historical labels**: all 26 rank-loss cases adjudicated (`adjudication_p5_posthoc.yaml`, fixed rule: states the fact, readable, current, authority ≥ label): 18 equivalent, 3 lower-authority restatements (not credited), 1 irrelevant, 4 missing required evidence (multi-hop). Post-hoc view `regression_145_adjudicated.yaml`; historical labels unchanged.
- [x] **16 unchanged documents re-published**: all PDFs; cause = OCR logic version ocr-2.1 → ocr-2.2 in the idempotence key (intended re-processing, harmless: same chunks, no duplicates). Investigation found a REAL defect: metadata-only changes (same bytes) were skipped as 'unchanged' → DOC-168 kept a stale `supersedes`; the same path would keep a stale ACL. Fixed (`ingestion/pipeline.governed_changes`, re-approval + audit of changed field names) + test.
- [ ] **Experiment-run latency unreliable under background load** (exp_020 p50 19 s vs balanced benchmark 1.48 s at the same time of night) → use `bench_serving.py` numbers for latency decisions only (as since P3).
- [x] **Superseded version in a current answer** (G5-C011 → DOC-152): the temporal parser treated the noun "chat history" as a comparison request (compare mode keeps superseded versions). Fixed: only version-sense "history" phrases switch on compare + regression test. C011's held-out result after the fix is not independent.
- [x] **Weak answer labels**: unit window fixed in P7 (the unit must belong to that number; `test_neighbouring_numbers_unit_does_not_count`); semantic scoring = independent judge, provisional until human calibration (EVALUATION.md P7 criteria).
- [ ] **False-premise questions** (G5-R014 Dubai office, G5-R070 L1 card limit): refusal label kept; P7 answer scoring should also accept a cited correction.
- [ ] **Supplementary unseen confirmation set** (planned in EVALUATION.md): needs ~10-15 new internal documents (only ~5 internal families unused) → P7, before any P7 tuning.
- [ ] **External-reference hashes**: 5/20 re-verified from retained raw bytes; 15 recorded hashes not re-checkable offline (only reviewed text copies kept) → keep raw HTML for future fetches (P11 or next corpus change).
- [ ] Assistant-written questions over an assistant-written corpus (accepted assumption 5); 40-case judge-calibration pack `data/eval/judge_calibration_p7.yaml` awaits user review in P7.

## Phase 5 corrective pass (2026-12-17)
- [x] Mixed questions dropped the document part; rate questions hit the expense table; headcount never reached SQL → clause routing + mixed orchestration (`sql/routing.py`), app-level eval (`scripts/eval_app.py`).
- [x] SQL answered broader questions silently (person/office/period ignored; value vs listing; "in INR" as filter) → guards return `unsupported` (G5-R002, G5-R032 fixed).
- [x] (P7: mixed measured end-to-end on held-out, 2/4) Real-model mixed-answer correctness not measured (RAM admission refused with other apps open) → re-run `scripts/eval_app.py --real-model --ids G5-D028..D033` in P7 with apps closed.
- [x] End-to-end held-out SQL correctness → P7 held-out: SQL 10/10, mixed 2/4 (heldout_p7).
- [ ] Policy for "document readable, data scope denied" (G5-R072 now answers only the document part) → P7 decision with the user.
- [ ] Template parser coverage: value aggregates asked as nouns ("Silver attainment in April") fall back to documents → P7 parser/LLM-SQL review.

## Phase 6 (2026-12-17) deferrals
- [x] Groq `gpt-oss-20b` errored on 2/4 live answer calls → P7 root cause: hidden reasoning tokens exhausted the 512-token budget; fixed (`reasoning_effort: low`, 1,024 tokens); screen 11/12, 0 errors (ADR 0025).
- [ ] Classifier benign false-mismatch 7.5 % (held-out half) → P8 adversarial review; consider metadata/semantic signals.
- [ ] No MFA / self-service reset; coarse address throttling → documented limitation (local prototype).
- [ ] Quota day boundary UTC vs Gemini Pacific reset → margin kept; revisit if quotas tighten (P7).
- [ ] Session expiry verified with a fake clock only (not waited live).
- [x] Out-of-process ingestion vs API Qdrant lock (P4 backlog) → governance publishes inside the API process under the answer lock.

## Phase 6 closing pass (2026-12-17)
- [x] Why panel shows actual provider/model, local vs hosted, fallback, verification status.
- [x] Retry/failed-call quota accounting; estimated-token admission (input + output allowance).
- [x] Retire / access-narrowing UI controls (owner head/delegate only).
- [x] Governance-path history regression tests (retire, ACL narrowing, follow-up context).
- [x] Browser walkthrough 18/18 (after the user allowed the credential read).
- [x] Hosted answer + attribution shown live in the browser (Groq, 2 requests).
- [ ] No audit screen for the auditor (API only) → optional, P10 UI polish.
- [ ] Local G5-R002 (restricted leave register) refused at verification → P7 generator/verifier.
- [ ] Local latency 35–122 s per answer → P9.

## Phase 7 (2026-12-17) findings and deferrals (phase-07-report.md)
- [~] **Version-conflict answering 3/10 on held-out (material)** — P7A: root causes fixed on dev (bare year, version refs, version note, change/identifier/date checks); dev fixtures 8→12/15 with 0 wrong answers; hosted validation + post-correction regression pending P7B. Original:: hosted models say "not answerable" for archived-version questions with the v1 row in context; local gives the current value for a past year; range/number checks drop "from 180 to 90" change claims. Fix on DEV fixtures only (archived-version, as-of-year, change questions), then confirm on a NEW unseen set (held-out now exposed).
- [x] (P7A: bound idioms are not negations; negation = heuristic suspicion, deterministic checks final before NLI) Negation check false drop (G5-T013: NLI neutral < 0.5 entailment bar) → dev fixture, refine governance or the bar.
- [ ] Payload scan "account" false positive on the public CISA document (G5-R057 always local) → P8 guardrail precision.
- [ ] (P7B plan: docs/experiments/p7/PHASE_7B_PLAN.md; judge now resumable) Finish held-out judging after the quota reset (Groq judges Gemini-served, Gemini judges Groq-served; batch 3, pace 20 s); judge–human agreement after the user reviews `var/review/judge_calibration_calib_local_v3.md`.
- [ ] Likely scorer false negatives (T023 "12 months" vs "12-month", C002 paraphrase, T043 "does not specify") → judge/human review; labels unchanged.
- [x] (P7A: measured, see MODEL_REGISTRY) Local 4B challenger (qwen3:4b Apache-2.0 / phi4-mini MIT, ~2.5 GB) — needs the user's download approval; also resolves the Qwen research-licence item.
- [ ] Regression suite (145) not re-run in P7.
- [ ] Part-coverage note off: lexical sub-question coverage scores correct answers 0.33–0.5 → better measure.
- [x] (P7A: `data/eval/confirm_p7b.yaml`, 12 cases, frozen, labels await user review; evaluate in P7B) Supplementary unseen confirmation set still not built (needed after any corrective tuning).
- [ ] P7A: quotes from OCR-scanned archived versions (DOC-095/096/142 style "L3� 1,200") often fail exact quote matching → safe refusals (V7-06/08/12, R021/R051). Options (need user approval; citation-integrity trade-off): OCR-normalised quote matching, or clean re-OCR of archives. P8/P9.
- [ ] P7A: mixed-question clause split now accepts "…, and at what …"; held-out mixed 2/4 needs the P7B post-correction rerun (T059 looks like a scorer false negative: "outside of an office network").
- [ ] P7A: held-out RAM sampler missed `llama-server.exe` (Ollama runner) — fixed; held-out model RSS not recorded (min available 3.2 GB stands).
- [ ] P7A: eval scorer labels a `must_not` hit as "leak" even when the persona may read the document (V7-15 before-fix was a wrong answer, not an authorization leak) → split outcome "forbidden_value" vs "leak" (P8 eval hygiene).

## Phase 7C (2026-12-18) follow-ups (phase-07-report.md, ADR 0026)
- Live end-to-end role run with the real model and the restarted app (pending at time of writing).
- Confidential answers ~30 s locally: GPU serving or a faster local runtime is the real fix (P9/P10).
- General answer-relevance threshold (0.2) unchanged for non-sensitive questions: recalibrate on dev
  in P8 with the stronger "asked attribute" rule if nearest-fact answers persist.
- Sensitive-topic phrasings: extend `data/sensitive_topics.yaml` from live logs; add a "who reports
  to X" directory lookup.
- Hosted serving shares the free quota with Phase 7B; run 7B before heavy demo use.
- P7D: Silver H1 attainment (G5-R062) answered from the wrong row by both local and hosted models; needs a
  period-total-row hint or SQL routing of report aggregates (P8/P11 candidate).
- P7D: local 3B joins OCR table headers to rows in quotes ("Grade: L3._INR3,500"): refused correctly; consider
  a header-cell-aware match for scanned tables (must stay within one source line + its header).
- [~] P7B: OCR digit misreads verify ("165minutes" for 15 minutes, G5-T039) — P8: low-confidence (< 0.80) numeric tokens refused; mechanism covers the T039 token (0.49) but T039 is held-out and not re-scored; high-confidence misreads remain.
- P7B: OCR-verified off-target answer passes relevance 0.33 (G5-T051) — revisit relevance with dev evidence in P8/P11.
- [x] P7B: payload scan "account" false positive on security handbook forces local serving (C7-01) — fixed P8 (account needs ≥ 8 digits); DOC-019 no longer hits.
- [~] P7B: router sends "how many Sev2/Sev3 incidents trigger…" (policy) to SQL personal scope (C7-09) — P8 threshold rule, dev 16/16; C7-09 is exposed and NOT re-scored (needs a fresh unseen check).

## Phase 8 follow-ups
- [ ] Poisoned documents with plain false statements (no instruction text) pass all automated guards; rely on departmental review — consider a "changed policy value" diff alert at review time (P10A).
- [ ] OCR rule refuses some correct low-confidence values (V7-08 "1,200" @0.49); clean re-OCR of the 3 archived scans would recover them.
- [ ] Input rules miss novel phrasings (detection 72–77 %); classifier rejected (13 % benign FPR); revisit a security-vocabulary-aware classifier or threshold sweep on dev only.
- [ ] Fresh unseen check of C7-09-style threshold questions and T039-style OCR cases (exposed cases were not re-scored).

## Phase 9 (2026-12-18) deferrals and findings (phase-09-report.md, ADR 0028)
| ID | Item | Why deferred / finding | Owner | Status |
|---|---|---|---|---|
| D9-1 | Final-answer cache | Needs identity/ACL-revision/doc+index-revision/date/config key + cross-user, revocation, retirement, version-replacement tests; not provable safely in budget → stays **disabled** (query-embedding cache already exists) | P10A/11 if time | deferred |
| D9-2 | Deterministic (no-LLM) policy answers | Applicability/effective-date/version selection would duplicate the verified RAG path; high risk of question-specific shortcuts | post-core | deferred |
| D9-3 | Local latency still 22–85 s per document answer | Prompt processing on CPU dominates (≈30–75 tokens/s, highly variable with other apps). `num_thread` 6/10 inconclusive (noise > effect). Candidate levers, each needing a dev regression check: `context.max_evidence_tokens` 1800→1200, Ollama `OLLAMA_FLASH_ATTENTION`/KV-cache quantisation (server env, user-run), GPU | P10/11 | open |
| D9-4 | LLM unloaded to make room for the reranker at ~3.8 GB free (≈2 s reload + lost prefix cache) | correct per admission policy; lower `min_free_ram_gb` only with a measured paging test | P11 | open |
| D9-5 | Hosted answers may overlap: quota check→record was not atomic | fixed in the P9 closing pass: atomic `reserve`/`settle` (ADR 0028) | P9 | done |
| D9-8 | Cancel during Ollama prompt reading frees the model only when reading ends (≤ ~60 s) | Ollama sends no headers before the first token; documented limitation | — | accepted |
| D9-9 | Local p50/p95 rose 38.8→49.2 s / 84.4→96.1 s; memory pressure likely, code regression not conclusively excluded; adaptive reranker residency = future idea | same-sitting A/B needed | P11B | open |
| D9-6 | Feedback→trace→fix→regression demo; backup/restore drill; dashboard polish (charts, filters); Playwright test of the Control Center | time budget | P11 | deferred |
| D9-7 | RAG permission denials appear as `refused_no_evidence` in metrics | by design (deny = not found); only explicit rules count as `refused_permission` | — | accepted |
| D11A-1 | No live verified document answer in 11A: both smoke questions refused by memory admission (`resource_unavailable`, ≈4.7 GB free with Edge open) | close other apps / run before 11B eval | P11B | open |
| D11A-2 | Citation viewer is a modal drawer (backdrop) rather than a docked panel beside the chat | timebox | — | deferred |
| D11A-3 | Tertiary text `#71717A` on `#09090B` is 4.1:1 (< 4.5:1) — used only for hints/metadata | tune token if required | P11B | open |
| D11A-4 | Brand reveal checked in Edge (Chromium) only; Claude desktop browser pane drops the session cookie after login (walkthrough used Playwright) | test Firefox/other GPUs if needed | — | deferred |
| D11A-5 | UI quick wins (post-review): softer composer focus glow (titanium idle, cyan on typing); metallic ring avatar for assistant; move outcome hint below the answer; no Copy on system notes (stopped/cancelled); semantic colours for Control Center outcome bars; lift tertiary text to ≥4.5:1 (closes D11A-3) | deprioritised for 11B (deadline) | after 11B, if time | deferred |
| D11A-6 | UI improvements: history grouped Today/Earlier; conversation title header; docked citation panel on wide screens (closes D11A-2); static ring mark on login | deprioritised for 11B (deadline) | after 11B, if time | deferred |


## Phase 11B (2026-12-18) outcomes and open items (phase-11b-report.md)
| ID | Item | Status |
|---|---|---|
| D11A-1 | Live verified local document answer | **closed** — CHRO confidential answer verified in Edge (45.8 s) with apps closed |
| D9-6 (part) | Backup/restore drill | **done** for SQLite catalog + business DB (scratch copy); Qdrant store not drilled (rebuild via `ingest`) |
| D11B-1 | Held-out 80 not re-run live in 11B (quota); final number is a replay of 7B answers | open — re-run after a quota reset if needed |
| D11B-2 | Faithfulness / independent judge calibration | **done 19 Dec (small n)**: faithful 92.5 % (49/53, Gemini judge, held-out); judge vs human 20/20 correctness + faithfulness (one reviewer). Larger/multi-reviewer calibration = future work |
| D11B-3 | 3B local model miscopies numbers / rewrites scanned-table rows → fail-closed refusals; loosening verification rejected | open (larger local model or GPU) |
| D11B-4 | nDCG not implemented in the retrieval evaluator | open |
| D11B-5 | Test upload `UPL-D1EC9B11E2` (synthetic "Shift handover checklist P11B") left published | retire if unwanted |
| D11B-6 | Fresh-clone install on a second machine not executed | open |

## Phase 10 (2026-12-19) deferrals (phase-10-report.md, ADR 0030)
| ID | Item | Status |
|---|---|---|
| D10-1 | Voice input (local STT): no local Whisper installed; download + RAM approval needed | deferred |
| D10-2 | Text-to-speech | deferred |
| D10-3 | Vision model (diagrams/scenes); OCR text only today | deferred (RAM) |
| D10-4 | Image-region highlight in the citation viewer (bbox is stored; viewer shows text) | open |
| D10-5 | Attachment answers use the local 3B model only (CONFIDENTIAL) → ~30 s; no hosted path by design | accepted |
| D10-6 | "Request to add to knowledge base" from an attachment (route through department upload/approval) | open — use the existing Documents upload |
| D10-7 | Combined-question similarity threshold 0.62 set by inspection, not tuned on an eval set | open |
| D10-8 | A processing thread that exceeds the timeout keeps running to completion (bounded by page limit + Tesseract 120 s/page); the slot stays busy meanwhile | accepted |
