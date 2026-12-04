# ADR 0007 — Native parsers, permissive licences and local OCR
Status: accepted (Phase 1 baseline; heuristics revisited in Phase 2)

## Context
The corpus mixes born-digital PDF, scanned PDF, DOCX, PPTX, XLSX, CSV, HTML and Markdown. Each
answer must cite a page/section/row, so parsers must keep structure (headings, table rows, slide and
sheet numbers) and exact character offsets. Every uploaded file is untrusted. Budget: CPU only, no
paid services, permissive licences preferred.

## Alternatives
| Option | For | Against |
|---|---|---|
| **Per-format native parsers (selected):** pdfplumber + pypdfium2, python-docx, python-pptx, openpyxl (`data_only`), csv, BeautifulSoup | Licences MIT/Apache/BSD; structure-aware; small | More code than one converter |
| PyMuPDF | Fast, excellent layout | **AGPL-3.0** — would force our code under AGPL if distributed |
| unstructured / docling | One API for everything | Large dependency trees (torch/layout models), RAM, slower on CPU |
| Tesseract (installed system-wide) | Mature OCR | System binary outside the lock file; word spacing/table cells needed tuning; harder to pin |
| **RapidOCR (ONNX) + English PP-OCRv3 recogniser (selected)** | `pip` installable, pinned, CPU ONNX, Apache-2.0 | Bundled zh+en recogniser dropped spaces → separate 9 MB English model fetched once |

## Decision
`ingestion/parsers/` has one module per format family, dispatched by extension. Safety checks run
**before** parsing (`ingestion/safety.py`): extension allowlist, size, PDF magic bytes, zip-entry
traversal, macro (`vbaProject.bin`) markers, compression ratio/total size, UTF-8 and NUL checks.
Encrypted/corrupt/empty/unknown-classification/low-OCR-confidence → `quarantined` (audited, no
chunks). Spreadsheet formulas are never executed (cached values only). HTML scripts, styles and
hidden elements are dropped and reported as warnings. Pages without a text layer go to OCR inside
the heavy-model lock; the OCR engine is released after each document.

Parser and chunker versions form the dedup key, so a parser fix re-processes only affected files.

## Evidence
20/20 Phase 1 items parsed and published; OCR scans DOC-069/DOC-088 parsed with per-line confidence
≈0.82–0.998; known OCR artefacts (`L1INR2,000`). Security tests: `tests/security/test_ingestion_security.py`.

## Consequences / how to change
Layout heuristics (bold + 1.15× median font = heading; bottom 7 % = footer) are measured on this
corpus only — Phase 2 evaluates parser quality on harder documents. Add a format = new parser module
+ `PARSER_VERSIONS` entry + safety rule + test. Not yet: parser timeouts/isolated worker process,
antivirus scanning (ClamAV) — tracked in BACKLOG.
