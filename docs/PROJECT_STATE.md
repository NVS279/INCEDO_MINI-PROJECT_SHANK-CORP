# PROJECT STATE (read first each session; keep ≤ 60 lines)
**Current phase:** 10 (reduced: attachments + OCR) **APPROVED WITH MINOR DEFERRALS (user, 19 Dec)** and merged into `master` (branch
`p10-multimodal` kept; recoverable 11B baseline `45b0670`). Report `docs/phases/phase-10-report.md`, ADR 0030. check 662 passed, cov 83 %,
vitest 29; replay 0/115 diffs vs 11B (held-out 68/80 replay unchanged); hosted-egress confirmation test (attachment-only/combined/follow-up/
fallback) passes, 0 hosted calls. Live Edge: attachment answers verified (18/14/16 s local), cross-user 404, withdraw on delete.
P10 open: attachment-free LOCAL document answer not live-verified ("Low memory" at 6.1 GB free); 24 h retention purge runs only at API start;
a timed-out processing thread runs to completion in the background; voice, TTS and vision models deferred (BACKLOG D10-1…D10-8).
**Phase 11B (official, unchanged):** final QA/eval/delivery 22:45→23:30 IST 18 Dec (`docs/phases/phase-11b-report.md`); APPROVED by the user (18 Dec).
11B: protocol frozen first (`e2cf15b`); no answer-pipeline
change; unseen `confirm_p11b` 11/12 (L), `confirm_p7b` 12/12 (L), held-out 68/80 (replay); Edge walkthrough 4/4 incl. local CHRO
answer 45.8 s and upload→independent approval→publish; hosted p50 3.4 s (n=27), local p50 30.8 s (n=5); check 638 passed, cov 83 %,
vitest 25; 0 leaks. Final summary `docs/FINAL_EVALUATION.md`; demo `docs/DEMO_GUIDE.md`. Quota left 18 Dec UTC: Gemini 11, Groq ≈0;
reset 05:30 IST. Elapsed total ≈ 18.6 h. Phase 11A approved with deferrals (18 Dec).
**Phase 8 decision (user):** APPROVED WITH DEFERRALS — simulated held-out 46/46; live 13/14 (92.9 %) < 95 % (wording
corrected); 0 leaks; benign FPR 0/40; residual: plain-text poisoning (dept review), OCR-confidence trade-off, eval sets share an
author/attack families. Official P7/P8 numbers unchanged.
**P9 deferrals:** BACKLOG D9-1…D9-7 (answer cache off, deterministic policy answers, local latency/RAM swaps, atomic quota
reservation, feedback→fix demo, backup/restore drill, dashboard polish/Playwright).
**Phase 7 decision (user, 18:30 IST 18 Dec): APPROVED WITH DEFERRALS** — correctness 81.5 % official / 75 % unseen
< 85 %; citation 88.7–92.5 % < 95 %; refusal 86.7 % < 90 %; judge/human calibration incomplete; OCR digit misreads
G5-T039/T051; router misroute C7-09. Official 7B numbers unchanged (66/80, 9/12, 0 leaks). See phase-07-report.md.
**Last approved gate (by the user):** Phase 11B (18 Dec); 11A (with deferrals); Phase 9 (with deferrals); Phase 7 (with deferrals); Phase 6 (approved with deferrals, P7 instruction); Phase 5 (accepted with deferrals, 2026-12-17); Phase 4 · **Last commit:** `git log -1` (local only; never pushed)
**Execution rules:** V4.1 amendment (ADR 0018). Standing rule: report component-, integration- AND
live-application-level verification separately in every phase.
**Budget used:** P5 4.3 h + corrective ≈0.65 h; P6 ≈0.8 h + closing ≈0.75 h (commit/`date` times).
P7 ≈2.5 h (21:09–23:35); P7A ≈1.2 h (23:38–00:50). Total ≈ 11.0 h of 20 h → ≈ 9.0 h left; P7C started 13:30 IST 18 Dec (see report). Deadline 2026-12-19 10:00 IST.
**Sign-in:** real login (ADR 0022). Demo passwords: `tasks.py accounts seed-demo` →
`var/secrets/demo_credentials.local.txt` (git-ignored; never print/commit).
**Hosted:** default OFFLINE; opt-in `SHANK_PROFILE=hosted` (ADR 0023/0025): groq `openai/gpt-oss-20b` →
gemini `gemini-3.1-flash-lite` → Ollama (openrouter disabled; reasoning_effort low, output budgets).
P7 used Groq 69 req/98,992 tok, Gemini 49, OpenRouter 12 (UTC day 2026-12-17). Keys only in `.env` (never read by the assistant).
**Never:** click/override 360 Total Security prompts; push; paid resources.

## Active configuration (production, `configs/base.yaml`)
- P8 guard stack (ADR 0027): `guardrails.*` all on — input rules, upload scan quarantine, output guard, OCR low-confidence
  numbers (`var/ocr_lowconf.json` from `scripts/ocr_confidence.py`; re-run after any re-OCR). Classifier rejected (13 % FPR).
- Profile `offline` (default); `hosted` profile = opt-in, gate passed (P6); providers allowlisted with quotas.
- Answer model `qwen2.5:3b-instruct` (research licence; P7 bakeoff), prompt `answer_v3` (P7), num_ctx 4096,
  `est_ram_gb` 3.6, `min_answer_relevance` 0.2 (ADR 0017).
- Chunker `recursive-1.1:300/380/30` table-aware; embedder `BAAI/bge-small-en-v1.5`, contextual prefix.
- Retrieval: **weighted 0.5 BM25 (FTS5, ACL in SQL) + dense** (ADR 0014); reranker
  **bge-reranker-v2-m3 INT8, pool 5, 256 tokens** (ADR 0015); adaptive **off** (ADR 0016); per-document
  pool cap **off** (ADR 0020); intent pool + decomposition **off** (ADR 0021); context optimise + `list_parts` on. Active index `chunks_8b119cdc8c7f` (2,009 chunks; P5 experiments ran on `chunks_b229c76d6921`, identical except the DOC-053 date line).
- SQL route on (`sql:`): template NL→SQL over `var/business.sqlite` (`tasks.py business-db`), ADR 0020.
- OCR Tesseract 5.5.0, `OCR_LOGIC_VERSION` ocr-2.2 (UTF-8 decoding fix). Workspaces keyed on parser version.
- Corpus 180 items (178 published + DOC-097/117 quarantined). Eval: FROZEN `data/eval/golden_p5.yaml` (200: dev 120 / test 60 / confirm 20) + the 145 exposed cases as regression suite.
- P7A: `context.version_notes` on; bare year = calendar range; version refs → compare mode; `generation.think` (qwen3 only).
- P7C: `guardrails/sensitive.py` + `data/sensitive_topics.yaml` (who may learn what about whom); `generation/profile_answer.py` (about me, directory heads, personalised policy); quote match case-insensitive, OCR glyphs ignored for scans; `generation.serve_keep_alive: 10m` (API).
- P7D (14:50–15:15 IST, 1 h approved): `generation.claim_prune_ratio: 0.4` drops unasked padding claims (0 change on 8 dev replay sets); stricter answer-level threshold measured and rejected (would cost correct answers, catches none). Live PDF re-run in report; open: Silver H1 attainment row error (G5-R062), local 3B OCR-table quotes. Elapsed total ≈ 13.6 h of 20 h.
- P7B (16:15–17:05 IST): held-out regression 66/80 (was 63/80), wrong refusals 8→4, p50 4.1 s, 0 access/egress leaks, 1 scorer forbidden-string flag (OCR misread, T039); unseen confirm 9/12. Fixes after run: prune off, guard records-policy exemption, dash folding (dev unchanged, 793 guard Qs unchanged). Post-hoc replay 68/80. Elapsed ≈ 14.6 h of 20 h (+1 h allowed).
- Verification (ADR 0024 + 7A addendum): claim form, absence claims, numbers, unit-bound, entity/relabel, range, local NLI deberta-v3-xsmall ONNX (contradiction ≥0.8 drops; negation needs entailment ≥0.5). Quote repair, part-coverage note, decomposition: off.
- Ollama: start manually (RUNBOOK); stopped after runs. Never run `ollama list` first.

## Key measured numbers (P7 held-out, hybrid, frozen) — 63/80 overall; answers 50/65; multi-hop 11/12; SQL 10/10, mixed 2/4; refuse 13/15; citations 44/48 (gold) 45/48 (support); 0 leaks; p50 6.7 s p95 42.5 s. Judge: 3 cases only (quota) — provisional.

## Completed — FEATURES F0.x–F7.12; ADRs 0001–0025; experiments exp_002–exp_030
P4: FastAPI (`tasks.py run`, loopback, dev personas ≠ auth), SSE stage progress + verified answer once, owner-scoped
re-authorized history (migration 0003), citation viewer (exact/approximate page boxes, text spans), React UI,
vitest 7 + live Playwright (system Edge) 4. API owns embedded Qdrant: don't `ingest` while it runs.
P3 details: phase-03-report.md.

## Key measured numbers (P5, evidence-level; ADR 0020)
- Regression (145 historical labels): R@1/R@5/MRR 0.750/0.958/0.893 (P3, 63 items) → 0.625/0.917/0.809 (180 items).
- P5 dev 120: 0.601/0.880/0.798; held-out test+confirm: 0.763/0.956/0.905, 0 leaks. Multi-hop all-hops dev 7/16, held-out 11/12.
- Serving p95 2.20 s (> 2 s, P9). SQL (structured scoring, hardened parser) dev 21/21, held-out 14/14, 0 leaks.
- Hardening (ADR 0021): post-hoc adjudicated 145: 0.758/0.958/0.902, multi-hop 5/11 (7/11 with decomposition, off: p95 5.4 s).
  Eval views: errata `golden_p5_v1_2.yaml`, `regression_145_adjudicated.yaml` (post-hoc), `sql_expectations_p5.yaml`.

## Commands
`python scripts/tasks.py setup|run|ui-build|ui-test|check|test|test-fast|test-security|test-integration|lint|typecheck|ingest|ask|eval|experiment|answer-report|bench-serving|cleanup|fetch-models`
Experiment: `scripts/run_experiment.py CONFIG --mode retrieval|full [--variant V] [--resume] [--ids A,B]`.

## Open risks / deferred (details: BACKLOG.md)
1. Multi-hop 50 % and correctness 77.5 % < gate: 3B generator merges/paraphrases multi-source claims → P7 bakeoff / per-part generation.
2. P3-052: authorized near-miss distractor answered instead of refused → claim–question entity check (moved P5 → P7: not in the P5 instruction scope; D3-3).
3. Claims that echo sub-questions pass verification (P3-025) → claim-form check (moved P5 → P7; D3-6).
4. Serving p95 2.25 s on the 180-item index (> 2 s); MiniLM pool 10 0.81 s but significant MRR loss (P9, D3-4).
5. API owns the embedded Qdrant store; ingestion through the API in P6. Cancel can't abort an in-flight LLM call (P9).
6. Eval sets assistant-validated (not human-approved); 40-case calibration pack awaits user review in P7. 3B noise ±4 cases run to run.
7. `tasks.py check` ≈ 2.5 min (377 tests, coverage 84 %).
8. 360 Total Security blocks assistant PowerShell → use Bash/Python.

## Finalisation checklist (19 Dec, before 10:00 IST) — not started
Still open from evaluation: correctness/citation/refusal below targets (P7 deferrals), faithfulness provisional 92.5 %, calibration pending (D11B-2).
1. Verify actual hosted provider quota availability and reset conditions (reset 05:30 IST).
2. Faithfulness: DONE provisionally (19 Dec, 11 Gemini calls): faithful 92.5 % (49/53) on held-out, judge-vs-deterministic
   agreement 90.6 % (kappa 0.68). **USER TODO:** fill `human_verdict` in `data/eval/judge_calibration_heldout.yaml` using
   `var/review/judge_calibration_p7b_heldout_regression.md` (20 cases), then the judge can be called calibrated.
3. Reconcile final evaluation sample counts and partial-correctness reporting.
4. Verify ordinary local document answering with sufficient available RAM (P10 open item).
5. Perform user-requested minor frontend refinements.
6. Make only essential, validated improvements without compromising existing metrics.
7. Run final security, regression and production-build checks.
8. Verify README, RUNBOOK, DEMO_GUIDE and FINAL_EVALUATION.
9. Audit repository contents and Git history for secrets, sensitive runtime data, licensing and large files.
10. Prepare and rehearse the video demonstration, reserving sufficient hosted API quota.
11. Record the demonstration.
12. Push to GitHub only after explicit user approval.
13. Complete submission before 10:00 AM IST on 19 December.

## Earlier next (11B approved)
Demo per `docs/DEMO_GUIDE.md` (fresh quota after 05:30 IST). Optional after the gate: BACKLOG D11B-*, D11A-5/6 UI polish, Phase 10 (postponed).
