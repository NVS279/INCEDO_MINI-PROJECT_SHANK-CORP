# ADR 0009 — Grounded generation, deterministic verification and enforced publishing authority
Status: accepted (provisional baseline; NLI entailment added in Phase 7)

## Context
Answers must be grounded in authorised evidence, cite exact quotes and never reveal that restricted
documents exist. A 3B local model can paraphrase wrongly, invent numbers or cite text it was not given.

## Decision — answer path
1. Authorised retrieval (ADR 0008). No authorised evidence ⇒ generic refusal **without calling the
   model**. The refusal text is identical for "does not exist" and "not permitted".
2. Prompt (`configs/prompts/answer_v1.yaml`): evidence is untrusted data in delimited blocks with
   ids E1..En; JSON-schema output `{answerable, claims[{text, citations[{evidence_id, quote}]}]}`;
   temperature 0, fixed seed, no streaming; one bounded repair attempt for invalid JSON.
3. Deterministic verification (`generation/verification.py`): evidence id must belong to this
   request; the quote must occur in the cited chunk ignoring **only** whitespace and quote/dash
   style (an ellipsis splits it into parts that must appear in order); the citation then shows the
   exact source text of that span. Every number in a claim must appear in the **source line(s)**
   of its verified quotes (one table row / OCR line / paragraph) or in the question — so a claim
   cannot borrow a value from another row of the same table chunk. URLs/markdown/HTML stripped.
   Failing claims are dropped; nothing left ⇒ refusal; some dropped ⇒ `partial` with a notice.
4. Release-time re-authorisation of cited documents (TOCTOU), then server-built citations (title,
   version, effective dates, section, locator, quote, document span) from the catalog.
5. Model/RAM/egress failure ⇒ `unavailable`, never counted as a correct refusal.
6. Answers carry a *provisional verification* label until NLI exists; developer CLI only.

## Decision — publishing authority (deterministic code)
`auth/authority.py`: submit requires L3–L5 in the owner department (Admin/IT admin roles grant no
content rights); approval requires approver ≠ uploader and department head or unexpired delegated
reviewer; joint documents need every owner's approval; everything is written to the hash-chained
audit log (`core/audit.py`). Seed import uses the same path (no bypass).

## Alternatives
LLM-as-judge verification (non-deterministic, costs a second model call, can be injected);
citations from model text (fabrication risk); streaming tokens (unverified text visible).

## Evidence
Security tests `tests/security/test_answer_security.py` (fabricated quote, invented evidence id,
restricted canaries never in the prompt, unknown identity, link stripping, no outbound egress).
Full-run metrics: `docs/experiments/exp_001.md`.

## Revision during Phase 1 (measured, not assumed)
The first full exp_001 run showed the first verifier was wrong in three ways: (a) numbers glued to
letters by OCR (`INR3,500`) were not recognised; (b) quotes that joined OCR lines without a space or
wrapped text in `...` were rejected; (c) citation spans drifted after block separators because
whitespace collapsing changed offsets. Fixed with whitespace-only matching that maps back to exact
source offsets, ellipsis parts, and row-level number support. Genuine model errors (an invented
table header, a non-contiguous quote) are still rejected. Unit tests cover each rule.

## Limits
Quote + number checks are necessary, not sufficient: a claim can quote real text and still draw a
wrong conclusion. Phase 7 adds NLI and the model bakeoff.
