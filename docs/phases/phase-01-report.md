# Phase 1 report — Offline walking skeleton
**Status:** complete, awaiting approval (gate reached 2026-12-04). Phase 2 not started.

## Goal
Build the thinnest end-to-end path: generate documents → ingest safely → index → authorised
retrieval → grounded local answer with verified citations or an honest refusal → measured baseline.
Everything runs offline, at zero cost.

## Delivered vs planned (`docs/phase_plans/01.md`)
| Plan item | Delivered | Evidence |
|---|---|---|
| 20 docs from master facts (all formats, version pair, scan, table, spreadsheet, slide, ACL-restricted) | 20/20 items: pdf 4, scan 2, docx 3, xlsx 3, csv 2, pptx 2, html 2, md 2; byte-deterministic | F1.1, `data/metadata.csv`, integration test |
| Wrong-owner fixture kept outside the corpus | `data/fixtures/security/` | `test_wrong_owner_rejected_before_intake` |
| Deny-by-default read and publish scope, draft/approval state, authorised scripted import | `auth/`, `ingestion/pipeline.py`, hash-chained audit (chain verified OK, 489 events at last ingest) | F1.2, F1.8 |
| Parsing, metadata, OCR, offsets, dedup, quarantine, report | `ingestion/`; ingestion report `var/reports/ingestion_<rev>.json` | F1.3–F1.5 |
| Recursive chunker, light embedder, local Qdrant, filter before retrieval, version metadata | `chunking/`, `embeddings/`, `indexing/`, `retrieval/` | F1.6–F1.8 |
| CLI question → local Ollama structured output → verification → answer/refusal; provisional label; buffered; lock; RAM measured | `generation/`, `scripts/ask.py` | F1.9, manual queries below |
| ≥30 golden seeds incl. table, version, unanswerable, ACL; exp_001 | 44 cases; exp_001 retrieval + full | `docs/experiments/exp_001.md` |
| Tests: parsing, idempotence, corrupt/oversized/empty/encrypted, wrong owner, unauthorised query/URL, fabricated quote, no outbound | all present | `tests/security/`, `tests/integration/` |
| S09 as-of regression (Phase 0) | deterministic version selection in code | `tests/unit/test_as_of_and_versions.py` |

Not delivered (by design): API/UI (Phase 4), hybrid/BM25 + reranker (Phase 3), NLI (Phase 7),
login (Phase 6). The 4 external items are **synthetic stand-ins** (shortfall SF-EXT-P1).

## Design decisions
ADR 0007 (parsers, permissive licences, RapidOCR), ADR 0008 (chunking, BGE-small, revisioned
Qdrant, filter before scoring, as-of version selection), ADR 0009 (grounded generation, deterministic
verification, publishing authority), ADR 0005 updated (resident-aware admission). Architecture and
flows: `docs/ARCHITECTURE.md`. Structure map: `docs/PROJECT_STRUCTURE.md`.

## Tests and checks (actual)
- `python scripts/tasks.py check`: ruff clean · mypy --strict clean (70 files) · **128 passed**, 0 failed ·
  coverage **85%** (Phase 0: 91%; the evaluation runner, golden-set loader and real fastembed
  adapter are exercised by the experiment runs, not by unit tests — backlog).
- `validate-data` 5/5 PASS · `pip-audit` **clean** after upgrading Pillow 11.3.0 → 13.0.0 (76
  advisories; Pillow handles OCR page images from uploads) and fastembed 0.7.4 → 0.9.1 (0.7.x capped
  Pillow below 12) · licence report regenerated: no GPL/AGPL; `py_rust_stemmers` shows UNKNOWN in
  metadata (transitive dependency of fastembed; licence to verify before any distribution).
- Bugs found by these tests or runs and fixed: encrypted PDFs labelled corrupt; long paragraphs
  split without overlap; broken newline escape in `write_master_csvs`; verifier offset drift.

## Benchmark (exp_001, dev seed set, final run 4) — vs Phase 0
| Metric | Phase 0 | Phase 1 |
|---|---|---|
| Retrieval Recall@5 / MRR | n/a | 0.984 / 0.896 (31 gold cases) |
| Answer correctness | smoke 9/10 (given context) | 26/31 end to end |
| Correct refusals / leaks | n/a | 12/12 / 0 |
| Quote verification | n/a | 39/42 |
| Latency p50 / p95 | 2.7 s (short prompts) | 30.7 s / 65.7 s (718–2,449-token prompts) |
| Peak model RAM | 2.02 GB | 3.58 GB; minimum available 3.50 GB |
Run history (4 runs; runs 1 and 3 were invalidated by admission-lock bugs and are reported, not
hidden) is in `docs/experiments/exp_001.md`.

## Manual gate queries (`scripts/ask.py`, 2026-12-04; raw: `var/reports/manual_queries_p1.txt`)
| # | As | Question | Result |
|---|---|---|---|
| 1 | SCE-0057 (L3) | Domestic per diem for L3? | answered "INR 4,000" [1] DOC-085 v3 (2026-04-01 → present), verified quote, 36 s |
| 2 | SCE-0057 | …on 1 June 2025? | **refused** (model quote not found in OCR text; safe failure). Passed in eval run 2: not stable |
| 3 | SCE-0057 | Code name of FY2026-27 programme? (restricted) | refused, generic text; restricted chunk never in prompt |
| 4 | SCE-0271 (named grant) | same | answered "Project Kestrel" [1] DOC-175, verified (duplicate sentence, style) |
| 5 | SCE-0057 | Friday cafeteria menu? (not in corpus) | refused |

## Security / privacy review
- Filter before scoring + catalog re-auth + release re-auth; 0 leaks in 44 cases; canary tests show
  restricted text never reaches the prompt for unauthorised users.
- Network egress: offline mode; Ollama on loopback only, through the egress-ticketed transport;
  external-host test proves zero outbound calls; HF hub offline at runtime; downloads only via
  `fetch-models` (~74 MB). Hosted providers stay disabled until the Phase 6 gate.
- Audit stores question hash and length, never the answer text; committed experiment JSON has no
  answer or model output.
- Residual risks: no AV scan or parser sandbox/timeout; prompt-injection guard is rule-in-prompt
  only (P8); dev CLI trusts `--as` (no login until P6; dev only, no network exposure).

## Edge cases handled
Encrypted, corrupt, empty, oversized, zip bomb, macro, traversal, magic mismatch, bad encoding,
unknown classification, low OCR confidence, wrong owner, L2 submitter, joint-owner approval,
future-effective version, compare intent, unknown identity, invented evidence ID, fabricated quote,
number from another table row, links in output, model unavailable or RAM refusal.

## Known limitations / debt
Slow on CPU (~30 s per answer); 3B model not stable across runs and copies rows verbatim; strict
string-match correctness metric; small assistant-labelled dev set; the temporal parser treats
"FY2026-27" in a question as an as-of date (that FY's start); OCR artefacts; old Qdrant collections
accumulate; coverage dropped to 85%; Qwen research licence (non-commercial use only). See
`docs/BACKLOG.md`.

## What to learn
- Build every stage thin first, then measure: the eval exposed 2 lock bugs and 3 verifier bugs that
  unit tests missed.
- Security goes into retrieval filters, not into prompts.
- Citations must come from the server, not the model; verification must map back to exact offsets.
- "Unavailable" must be counted apart from "refused", or a broken run looks like a safe one.
- Measure memory as the OS sees it (RSS), not as a tool reports it.

Quiz: (1) Why is a Qdrant payload never cited? (2) Why does a quote from the L3 row not allow the
L4 number? (3) Why did run 1 score 1/12 refusals although nothing leaked?

## Reproduce
```
python scripts/tasks.py setup
python scripts/tasks.py fetch-models
python scripts/tasks.py corpus
python scripts/tasks.py ingest
python scripts/tasks.py check
python scripts/tasks.py eval
# Ollama (Git Bash): OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_QUEUE=8 OLLAMA_HOST=127.0.0.1:11434 ollama serve
python scripts/tasks.py experiment configs/experiments/exp_001.yaml --mode full
python scripts/tasks.py ask --as SCE-0057 "What is the domestic per diem for an L3 employee?"
```

## Next
Phase 2 — parsing intelligence, chunking and embedding experiments (`docs/phase_plans/02.md`).
Requires `APPROVED, begin Phase 2`. Open question for the user: fetch real licensed public
references to replace the 4 synthetic external stand-ins?
