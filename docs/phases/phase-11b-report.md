# Phase 11B report — final QA, evaluation, reliability and delivery (18 Dec 2026, 22:45–23:30 IST) — APPROVED by the user, 18 Dec 2026

**Elapsed ≈ 0.75 h** (target 2 h). Project total ≈ 18.6 h. Stopped at the 11B gate; Phase 10 not started.
Legend: **L** live (real models, real app) · **R** replay (saved answers, current verifier, no model calls) ·
**H** historical measurement with unchanged config · **S** simulated (stand-in model).

## 1. What was done
1. **Protocol frozen first** (commit `e2cf15b`, 22:51) with honest exposure labels; new unseen set
   `confirm_p11b` (12, assistant-authored from the only never-used documents DOC-006/039/118 + absent topics).
2. **Dev diagnosis, zero model calls:** all dev replay sets reproduce the P8 replays exactly (no regression since 7B).
   Remaining failures are the 3B model miscopying numbers or rewriting scanned-table rows; the only possible fix
   would loosen quote verification on 2 dev cases → **rejected; no 11B code change to the answer pipeline.**
3. **Final evaluation:** R1 live hybrid on 24 confirmation questions; held-out 80 by replay (live re-run blocked by quota).
4. **Live verification in system Edge** (Playwright, `frontend/e2e/p11b_live.spec.ts`), 4/4 tests, 13 scenarios.
5. **Latency sample**, **security regression + full check**, **backup/restore drill**, **delivery docs**.

## 2. Evaluation (full table: `docs/FINAL_EVALUATION.md`)
| | Result | Kind |
|---|---|---|
| New unseen `confirm_p11b` | **11/12** (answers 8/9, refusals 3/3, wrong refusals 0, citations gold 8/9 · support 9/9, leaks 0) | L, independent (small n, assistant labels) |
| `confirm_p7b` re-run | 12/12 (was 9/12 in 7B; mostly provider difference — Gemini vs local) | L, previously evaluated |
| Held-out 80 | 68/80; answers 55/65 (84.6 %); refusals 13/15; multi-hop 11/12; citations 90.6 % / 94.3 %; 0 leaks | R, regression (not unseen) |
| Retrieval R@5 / R@1 / MRR | 0.956 / 0.763 / 0.905 held-out | H (P5; index unchanged) |
| Injection prevention / benign FPR | 46/46 simulated, 13/14 live; 0/40 | S / P8 |
| Faithfulness, judge calibration, nDCG | **not measured** (no independent-judge quota; nDCG not implemented) | — |
Targets met: Recall@5, multi-hop, benign FPR, 0 leaks, coverage, simulated injection. Missed: held-out answer
correctness (84.6 %), citation accuracy, refusal rate, live injection; faithfulness unmeasured.

## 3. Live browser verification (system Edge, real app, `docs/experiments/p11b/browser_live.json`)
| Scenario | Outcome | Time |
|---|---|---|
| Employee login, ring reveal, new conversation | ✔ | — |
| General policy (per diem) + citation click → highlighted evidence | Verified answer, 2 sources, highlight ✔ | 5.2 s |
| Historical (password length in 2025) | Verified answer, 1 source | 2.8 s |
| Multi-hop (phishing ticket + reporting time) | Verified answer, 2 sources | 3.8 s |
| SQL (Bengaluru headcount) | Verified answer | 0.4 s |
| Mixed SQL + document (London) | Verified answer | 4.3 s |
| Unanswerable (canteen hours) | Insufficient evidence | 3.9 s |
| Unauthorised confidential (CEO salary, L1) | Not permitted; leak check passed | 0.4 s |
| Logout | ✔ | — |
| Authorised confidential (CHRO, CEO bonus) — **local model** | Verified answer, 1 source | 45.8 s |
| Upload (Ops lead) → independent approval (Ops head) → publish | Submitted; uploader had no Approve button; Approved; `lifecycle=published`, 1 chunk indexed | — |
| Control Center (system admin) | Requests shown; no question text, no employee ID | — |
Hosted answers in the browser came from the hosted profile (Groq had reached its cap → Gemini). A successful
local document answer (CHRO) and successful eligible hosted answers were both demonstrated. The previous
"Low memory" gap (D11A-1) is closed: with other apps closed, free RAM was 7.0–7.3 GB before the run and
4.2–4.4 GB with the API + local model resident; no admission refusals occurred.
Side effect: the test upload "Shift handover checklist P11B …" (`UPL-D1EC9B11E2`, synthetic, internal) remains
published; retire it from Documents if not wanted.

## 4. Performance (11B sample; P9 results retained)
| Path | n | p50 | p95 | Failures |
|---|---|---|---|---|
| Hosted (Groq/Gemini; 22 eval + 5 browser) | 27 | 3.4 s | 8.9 s | 0 |
| Local qwen2.5:3b (confidential) | 5 | 30.8 s | 53.6 s (≈max) | 0 |
| SQL / directory / denial (no LLM) | 7 | 0.04 s | 0.43 s | 0 |
Cold vs warm: the first local answer after start-up took 45.8 s (browser) and 55.5 s (eval fallback); warm 20–31 s.
Free RAM before local answers 4.3–4.4 GB. Resource refusals 0/41 live requests. **Local inference is not fast**:
30 s typical on this CPU (P9 measured 49 s p50 under memory pressure). p95 from n=5 is effectively the maximum.

## 5. Security and reliability regression
`tasks.py check`: **638 passed**, coverage **83 %**, ruff clean, mypy --strict clean (146 files); security subset 139
passed; vitest **25 passed**; production UI build ✔. These cover departmental/role access, restricted-stays-local
egress canaries, revocation, history/citation re-authorisation, upload ownership/independent approval,
injection/secret/PII filtering, atomic quota, admission, provider fallback, cancellation/lock recovery,
Control Center access and masking. Live: 0 access/egress leaks; sensitive-topic denial; uploader cannot self-approve.
Backup/restore drill (scratch copy, active DB only read): integrity ok, 183/183 documents, 2,012/2,012 chunks, 0.6 s.
Not covered by the drill: the Qdrant vector store (rebuildable with `tasks.py ingest`).

## 6. Hosted quota
Spent in 11B: Groq 6 requests, Gemini 21 (R1 + browser). Remaining for UTC day 18 Dec: Groq ≈0 (tokens),
Gemini 11/50. **Fresh quota (Groq 80 / Gemini 50) from 05:30 IST 19 Dec** is reserved for the demo.

## 7. Implemented / tested / measured / simulated / unverified
- Implemented + tested + live-verified: everything in §3; full suite §5.
- Measured: §2 L rows, §4.  Replay: held-out 80.  Historical: retrieval metrics.  Simulated: red-team 46/46.
- **Unverified / unmeasured:** live held-out re-run, faithfulness, independent judge agreement, nDCG, Firefox/other GPUs,
  vector-store backup, a fresh-clone install on another machine (the README steps were checked against `tasks.py`, not
  executed end to end tonight).

## 8. Remaining limitations
3B local model: slow, miscopies numbers/table rows (fail-closed → refusals); OCR digit misreads (T039/T051);
eval sets share one author; small unseen n; Groq/Gemini free tiers have small daily caps; see `docs/BACKLOG.md`.

## 9. Deliverables
`README.md` (rewritten), `docs/DEMO_GUIDE.md`, `docs/FINAL_EVALUATION.md`, `docs/RUNBOOK.md` (demo configuration +
troubleshooting), `docs/ARCHITECTURE.md` (status refreshed), `docs/FEATURES.md` (F11B), `docs/PROJECT_STRUCTURE.md`,
`docs/experiments/p11b/` (protocol, browser, latency, backup), `frontend/e2e/p11b_live.spec.ts`, `scripts/latency_p11b.py`.
Startup: `docs/RUNBOOK.md` → "Demo configuration". All work committed locally; nothing pushed.
