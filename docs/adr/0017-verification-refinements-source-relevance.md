# ADR 0017 — Verification refinements and source-side answer relevance
Status: accepted (Phase 3). Supersedes nothing; refines the Phase 1 verifier (spec 03-E).

## Context
exp_015 printed the raw model output for every failed case (re-run on the same workspace). In
four of six failures retrieval was right and the model's quote was a faithful copy of the source,
but the deterministic checks were wrong:

| Case | What the model did | Old check result |
|---|---|---|
| P3-012 | quoted the PNQ leave row but skipped its "Governing policy" cell | quote not found → refused |
| P1-009 | quoted `L1 INR 2,000`; Tesseract text is `L1° INR 2,000` | quote not found → refused |
| P3-025 | wrote "per the Expense Reimbursement Policy (Version 2)…" (copied the cited title) | "2" not in source line → correct claim dropped |
| P3-047 | wrote "The payment terms for the Bluefin MSA are…" over a payroll-run quote | relevance 1.0 (question words in claim) → off-target answer shown |

The first three made the system refuse true answers; the fourth let an off-target answer through.

## Decision
1. **Table-row quotes may skip cells, inside one row only.** If the exact quote is not found and
   it contains `|`, its cells (split on `|` / `...`) must each occur verbatim, in order, inside ONE
   source line. Cells of two rows can never be stitched together (test:
   `test_table_row_quote_may_skip_cells_within_one_row_only`). The citation shows the real source
   span from the first to the last quoted cell.
2. **OCR noise glyphs** `°` and `¦` are ignored on both sides of a match, like whitespace. Digits,
   letters and real punctuation are never folded (test: `test_ocr_noise_glyph_is_ignored_but_digits_are_not`).
3. **Cited titles are not value claims.** Before the number check, exact titles of the documents
   the claim cites are removed from the claim text. Any other number must still be in the cited
   source line or the question (test: `test_cited_title_is_not_a_claimed_number_but_other_numbers_are`).
4. **Answer relevance is computed from the sources only**: key terms of the question must appear
   in the cited source lines, cited titles/sections or the question's glossary expansions. Claim
   text no longer counts, because the model can repeat the question over an unrelated quote (test:
   `test_relevance_ignores_question_words_repeated_in_claim_text`). The threshold
   (`generation.min_answer_relevance`) is calibrated on exp_016 records, never set blind.
5. Every answer records the chunk IDs shown as E1..En (`route.context.chunks`) so verification can
   be replayed offline from the recorded model output.

## Why this does not weaken evidence integrity
Each rule still requires verbatim source text; no fuzzy or semantic matching was added. Rule 1 is
narrower than the existing ellipsis rule (which may span lines). Rule 3 removes only exact titles of
cited documents. Rule 4 makes the relevance check stricter. Entailment (NLI) remains Phase 7.

## Alternatives rejected
Fuzzy/edit-distance quote matching (would accept altered numbers); asking the model to re-quote
(another 10–30 s LLM call); dropping the number check for metadata (would let "2 hours" pass on a
"Version 2" document).
