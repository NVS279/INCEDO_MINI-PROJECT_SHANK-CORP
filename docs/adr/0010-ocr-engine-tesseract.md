# ADR 0010 — Switch default OCR engine from RapidOCR to Tesseract 5.5 (measured)
Status: accepted (Phase 2). Supersedes the OCR row of ADR 0007; RapidOCR stays as a config option.

## Context
Phase 1 recorded OCR artefacts (glued words such as `L1INR2,000`) on scanned policies. Phase 2 adds
two more scans (DOC-095 expense policy v1, DOC-135 WFH policy v1) and the real IRS page rendered as a
scan (DOC-069), so wrong OCR now breaks historical-version questions. A measured problem justified
a parser change (Phase 2 rule: change parsers only for a measured problem).

## Evidence (`scripts/ocr_quality.py` -> `docs/experiments/ocr_quality.json`, 200 DPI, both engines
run through the same `ocr_pdf_page` code against the generator's ground-truth text)
| Scan | Tesseract WER | RapidOCR WER | Glued words T / R | Seconds T / R |
|---|---|---|---|---|
| DOC-069 | 3.5 % | 7.0 % | 2 / 9 | 2.7 / 17.1 |
| DOC-088 | 5.9 % | 24.1 % | 4 / 24 | 2.1 / 15.2 |
| DOC-095 | 1.7 % | 20.5 % | 1 / 3 | 1.2 / 10.0 |
| DOC-135 | 2.8 % | 10.2 % | 1 / 5 | 1.1 / 9.4 |
RapidOCR reported confidence ≥ 0.95 while 10–24 % of words were wrong; Tesseract's confidence is
lower-calibrated but moves with the error (DOC-088: 0.78, the worst scan).

## Decision
`ingestion.ocr_engine: tesseract` (Apache-2.0; the already-installed user-level 5.5.0 CLI, no admin
rights, no new download). Words keep their boxes; lines come from Tesseract's own
(block, paragraph, line) ids (y-grouping reordered words on rotated scans). Mean confidence is
averaged over alphanumeric tokens only (punctuation confidences are noise); the quarantine threshold
stays 0.75. The engine id, version, DPI and `OCR_LOGIC_VERSION` are part of the parse-cache key and
of the idempotence key, so changing any of them re-parses scans and nothing stale is served.
Missing binary → `ocr_unavailable` quarantine (never invented text).

## Alternatives
RapidOCR with a larger recogniser (more RAM, still no word spacing); docTR/EasyOCR (torch, >1 GB);
higher DPI for RapidOCR (not measured; already 4-8x slower than Tesseract). Hosted OCR: forbidden (no
egress of internal content).

## Consequences / how to change
Tesseract is a system binary outside `uv.lock` → its version is recorded per document and checked
at start-up; a different version re-parses scans. Switch back: `ingestion.ocr_engine: rapidocr`.
Test: `tests/integration/test_corpus_and_ingestion.py::test_scans_are_ocrd_with_confidence`.
