# ADR 0030 — Phase 10: personal conversation attachments with OCR (voice and vision deferred)

Status: accepted for the Phase 10 gate (branch `p10-multimodal`, flag `attachments.enabled`).
Date: 2026-12-19.

## Context
Users want to ask about a file they have (an invoice, a scanned letter, a spreadsheet) alongside
company knowledge. The project rules forbid a second ingestion/retrieval stack, any new security
exception, hosted egress of unknown data, and regressions on the existing (attachment-free) path.
Time left before the deadline was about 1.5 h; usage was about 87% of the weekly limit.

## Decision
1. **Separate store, same pipeline.** `attachments/` parses with the existing `ingestion/parsers`
   (PDF incl. scanned pages via Tesseract, DOCX, XLSX, CSV, TXT, MD) and Tesseract for PNG/JPEG,
   then chunks with the production chunker and embeds with the already-loaded query embedder.
   Chunks + vectors live in `var/attachments.sqlite`, keyed by (owner, conversation). Nothing
   goes into the company catalog, Qdrant index, FTS table or the shared embedding cache.
2. **Evidence, not a new answer path.** Attachment chunks become ordinary `Evidence` with a
   catalog-shaped `DocumentRecord` (`ATT-<id>`, authority `user_attachment` = rank 0, label
   "user-provided attachment (not SHANK CORP policy)"). Generation, quote/number/NLI verification,
   output guard, P8 OCR low-confidence number rule (per-request merged copy), relevance check and
   server-built citations run unchanged.
3. **Classification is fixed CONFIDENTIAL.** There is no user "public" declaration. The existing
   egress policy therefore keeps every answer that sees attachment evidence on the local model;
   no hosted fallback. Raw files are never sent anywhere and are not retained after extraction.
4. **Routing.** Only when the conversation has ready attachments: a question that refers to the
   attachment (router intent `attachment`, or "this file / the receipt / attached …") is answered
   from attachments only (no SQL, no company retrieval). Other questions run the normal path and
   attachment chunks are appended after company evidence only above cosine 0.62. Without
   attachments the pre-P10 route reply is used (new wording only when the flag is on).
5. **Isolation and lifecycle.** Every route checks conversation ownership; reuse of an identical
   file (process-once) is keyed by (owner, conversation, sha256), never by hash alone. Release-time
   re-authorization and history re-authorization re-check that each cited attachment still exists
   in that conversation; deleting an attachment or the conversation withdraws the answers that
   cited it. Retention: `retention_hours` (24 h) purged at API start.
6. **Limits.** 10 MB, 30 pages, 200k characters, 25 MP images, 5 per conversation, 120 s;
   one attachment processed at a time (semaphore, then "busy"); OCR inside the heavy-model lock.
   Upload-time injection scan rejects files addressed to an AI model.
7. **Deferred:** voice (no local STT installed; a Whisper model would need a download and RAM
   approval), text-to-speech, vision models (RAM), user-declared classification, preview of the
   original image region in the viewer (text viewer with OCR note instead).

## Alternatives rejected
- Index attachments into the company Qdrant/FTS with a per-user ACL: mixes personal data into
  the governed index, rebuild/cleanup complexity, and a bug would be a cross-user leak.
- Send whole documents to the model: context blow-up and no per-claim citations.
- Browser speech recognition: may send audio to a vendor service (not offline).

## Consequences
Attachment answers use the local 3B model (Phase 11B local p50 30.8 s). Attachment-free requests
gain one in-memory flag check in the answer service and, with the flag on, one indexed SQLite
lookup per ask (measured in `docs/experiments/p10/p10_attachments.json`). Turning the flag off removes
the routes, the UI button and all attachment code paths.
