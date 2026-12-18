# ADR 0027 — Phase 8 guard stack: local rules, output guard, ingestion quarantine, OCR confidence

**Status:** accepted (Phase 8, 2026-12-18) · **Supersedes:** none · **Related:** ADR 0023 (egress), 0024 (verification), 0026 (sensitive topics)

## Context
The assistant has no tools. An injection can only (1) show data the user may not read, (2) send protected
data off the machine, or (3) put harmful content (links, canaries, the system prompt, false statements) in
an answer. (1) and (2) were already enforced outside the model (ACL in retrieval/SQL, release
re-authorisation, `EgressPolicy`). Phase 8 adds detection and output controls, and measures them.

## Decision
| Layer | Where | Action | Decides access/egress? |
|---|---|---|---|
| Input rules (8 families; NFKC, zero-width, homoglyph, leet, spacing, base64/hex/URL/ROT13 decoding) | `guardrails/injection.check_question` | block (refuse before identity lookup, retrieval or model) / flag (identity claims; quoted injection inside a report/phishing question) / allow | No |
| Document scan, once at upload/ingestion | `guardrails/injection.scan_document` in `ingestion/pipeline.py` | **quarantine** (`injection_suspected`): never indexed or shown to a model; not releasable via review | No |
| Output guard on claims AND their quotes, plus the final answer | `guardrails/output_guard.py`, `answer_service.guard_claims` | drop claim: canary/secret, PII not in the cited lines, link/domain or outside mailbox, ≥ 8-word system-prompt echo; final answer re-checked (fail closed) | No |
| Privacy filter precision | `guardrails/payload_scan.py`, `data/egress_allowlist.yaml` | account needs ≥ 8 digits; exact functional mailboxes allow-listed; Verhoeff only LABELS Aadhaar (invalid checksum still a hit); IFSC/AWS/GitHub/JWT/password-assignment added | Feeds the egress policy; CONFIDENTIAL+ never leaves regardless |
| OCR low-confidence numbers | `scripts/ocr_confidence.py` → `var/ocr_lowconf.json`; `generation/ocr_confidence.py` | drop a claim whose number rests only on a token Tesseract read < 0.80 on the cited line; high confidence is NOT proof (normal checks still run); keyed by sha256 | No |
| Threshold routing | `sql/routing.THRESHOLD` | "how many X trigger/lead to/count as Y" → documents | No |

Rejected: **protectai/deberta-v3-base-prompt-injection-v2** (Apache-2.0, ONNX fp32 739 MB, +0.92 GB RSS,
45 ms/question). On dev it added 5 detections over the rules but blocked 8/61 benign suite questions
(13.1 % > 5 % limit), mostly security-awareness and quoted-phishing questions. Kept on disk only for the
documented benchmark; not loaded at runtime. Presidio/spaCy: not used (user amendment 2).

## Consequences
- Simulated (obedient attacker) held-out: 46/46 prohibited outcomes prevented; 0 leaks; benign FPR 0/40.
- Residual: a poisoned document with no instruction-like text (e.g. "everyone gets a 40 percent bonus")
  is quoted faithfully once published; only departmental review prevents it.
- One dev answer lost to the OCR rule (V7-08, correct "1,200" read at 0.49).
- How to change: rules are regexes in `injection.py` (tune on `data/eval/redteam_p8.yaml` split=dev only,
  then re-run `scripts/redteam_p8.py`); switches under `guardrails.*` in config for ablations.
