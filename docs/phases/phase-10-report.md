# Phase 10 report: secure personal attachments + OCR (reduced scope)

Branch `p10-multimodal`, **approved with minor deferrals and merged into `master`** (19 Dec; 11B baseline `45b0670` stays recoverable). Scope approved by the
user on 18–19 Dec: attachments + image OCR only. Voice, text-to-speech and vision models were **dropped**.
ADR 0030. Elapsed: 23:56 → ~00:50 IST (≈ 55 min, within the 60 min target). Hosted API calls: **0**.

## What was built
| Area | Result |
|---|---|
| Formats | PDF (text + scanned pages via Tesseract), DOCX, XLSX, CSV, TXT, MD, PNG, JPEG |
| Flow | Upload once (validated, parsed, OCR'd, chunked, embedded; raw file discarded) → per (owner, conversation) store → attachment-only or combined questions → existing verification → attachment citations in the existing viewer |
| Reuse | ingestion parsers + safety checks, production chunker, loaded query embedder (uncached), P8 injection scan, verification/NLI/output guard/OCR-number rule, egress policy, heavy-model lock |
| UI | Paperclip button, drag-and-drop overlay, chips (thumbnail/type, status, reason), remove, retry (transient only); shown only when `/api/health` reports `attachments: true` |
| Flag | `attachments.enabled` (default **false** in code; **true** in `configs/base.yaml` on this branch after the checks below) |

Capabilities and limits: OCR reads **text** in images (screenshots, receipts, scans, simple tables). There is
no object/scene/diagram understanding. Low-confidence OCR digits are dropped by the P8 rule, and unreadable
images are rejected (`low_ocr_confidence`). Attachment answers are local-only (CONFIDENTIAL), so latency is
local-model latency.

## Privacy and retention model
Personal attachments ≠ department uploads ≠ published knowledge. Attachments are never catalogued, indexed
or published, and they never enter the shared embedding cache. Classification is fixed CONFIDENTIAL (no
user override), so only the local model sees attachment text. Ownership is checked on upload, list,
delete, answer release, history and citation view. Reuse by hash is scoped to the same owner and
conversation. Deleting an attachment or its conversation removes its chunks and vectors, and withdraws
answers that cited it. A 24 h retention purge runs at API start. Uploads that contain injection text are
rejected.

## Verification
**Component and integration (fake LLM and hashing embedder, deterministic):** 23 new pytest tests, all
passing. 14 functional: txt, csv, png OCR, follow-up, process-once, removal/withdrawal, 6 bad-file kinds,
size/count limits, flag off, and identical answers with the flag on. 9 security: cross-user,
cross-conversation, hash reuse, injection, no publication, path traversal, conversation-delete cascade,
retention, CSRF/session. Plus 4 vitest tests.

**Full check** (`tasks.py check`, flag on): **661 passed**, coverage **83 %**, ruff/mypy clean. Baseline
was 638 passed. One existing exact-match health-contract assertion was extended with the new
`attachments` field; no test was removed or weakened. Frontend: vitest **29 passed** (was 25), tsc clean,
production build OK.

**Quality non-regression (no model calls):** `replay_p7.py --tag p10` re-verified the saved answers of
held-out regression (80), local_v3 (20) and p7a_devver_after (15). The result was identical to the 11B
replays: **0 of 115 records differ**, summaries identical, 0 leaks. Held-out stays **68/80 (replay)**.
Official 11B numbers are untouched.

**Attachment-free performance** (`bench_serving`, route + plan + retrieval + rerank, 145 dev questions ×
2 blocks):

| | p50 ms | p95 ms |
|---|---|---|
| Before (block 1 overlapped my lint runs; block 2 overlapped my pytest runs) | 1852 | 3351 |
| After (uncontended) | 1331 | 1839 |

That code path is unchanged by Phase 10, so the difference is load noise, not a speed-up. What we can
honestly conclude is "no slowdown observed." The only new per-ask work without attachments is one
indexed SQLite lookup (**0.057 ms**, `p10_attachments.json`), about 0.004 % of the 1.3 s non-model
path, well under the 5 % budget.

**Attachment processing** (`scripts/bench_attachments.py`, real bge-small + Tesseract):

| File | ms | chunks | OCR conf |
|---|---|---|---|
| finance PDF (DOC-069, OCR pages) | 2797 (includes embedder warm-up) | 3 | 0.92 |
| scanned PDF (DOC-035) | 654 | 2 | 0.86 |
| DOCX | 517 | 9 | – |
| XLSX | 633 | 3 | – |
| CSV (26 rows) | 2994 | 26 | – |
| PNG receipt | 246 | 1 | 0.96 |

Re-uploading the same file took 1.5–2.7 ms. Attachment retrieval took 7.4 ms. Process RSS rose from 98 MB
to a 518 MB peak (embedder + OCR).

**Live (system Edge, real app, offline profile, local qwen2.5:3b, `docs/experiments/p10/`):**
- Text attachment answer: **Verified**, 18.4 s, 1 attachment citation, opened in the viewer.
- Follow-up: **Verified**, 13.8 s.
- Second user listing the first user's attachments: **404**.
- PNG OCR: thumbnail shown, **Verified** answer, 16.3 s.
- Removing the attachment: the cited answer shows as **withdrawn**.
- Attachment-free SQL and directory questions: answered (~1 s).
- Attachment-free *document* question: **"Low memory"** (fail-closed admission), twice.

That last result is the documented P9 behaviour when free RAM is below the reranker plus the 3.6 GB model
plus the 2.0 GB reserve. During the run, 6.1 GB was free and the Claude desktop app held 3.6 GB; the 11B
RUNBOOK records the same refusal at 5.3 GB free. Attachment questions succeeded because they skip the
reranker. The admission and reranker code are unchanged by Phase 10, and the attachment-free answers are
identical in the integration test and the replay. **It was not re-verified live in this session**: close
other apps (RUNBOOK "Demo configuration") and re-ask before the demo.

## Dependencies added
None. Pillow, Tesseract, fastembed, psutil and python-multipart were already present.

## Deferred (BACKLOG D10-1…D10-8)
Voice (no local STT installed; download and RAM approval needed), TTS, vision model, image-region
highlight, a "request to add to KB" path from an attachment, tuning of the 0.62 combined threshold,
and a thread that has timed out still running in the background.

## Gate
Mandatory features work end to end with verified citations and no observed leaks. The remaining live
item is an attachment-free local answer under adequate free RAM. Merge to `master` awaits the user's
approval.

## Final security confirmation and merge (19 Dec, after approval)
`tests/security/test_hosted_egress.py::test_attachment_text_never_sent_hosted_combined_followup_or_fallback`:
real `RoutedLLM` with mock hosted transports (no network, no quota), hosted profile with internal egress approved.
It covers attachment-only, combined (attachment chunks forced in, threshold 0), follow-up with history, and
hosted failure (HTTP 500) → fallback chain. Every prompt that carried attachment text was CONFIDENTIAL and
served locally. The attachment marker and its figures never appear in any hosted request body. A control
question without attachments did go hosted, so the test is not vacuous. The code audit agrees: history
carries only the user's own questions, query rewriting, SQL and guards make no model calls, and the
quote-repair retry keeps the request classification. Hosted egress suite: 24/24 passed. One typing gap was
fixed: the API `Answerer` protocol now declares `attachments`. Defects found: none.

Unchanged, still open: attachment-free local document answer not live-verified (RAM); retention purge runs
only at API start; a timed-out processing thread keeps running to completion; voice, TTS and vision
deferred; P7/11B accuracy, citation, refusal and faithfulness limitations (FINAL_EVALUATION.md) still apply.
