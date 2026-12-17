# ADR 0024 — Claim verification: deterministic checks first, local NLI second (Phase 7)

Status: accepted (Phase 7, 2026-12-17). Code: `generation/verification.py`,
`generation/claim_checks.py`, `generation/nli.py`. Tests: `tests/unit/test_claim_checks_p7.py`
(negative fixtures), `tests/integration/test_nli_model.py` (real model).

## Context
Phase 1–6 verification proved that every quote exists in the cited chunk and that every number
in a claim appears in the quoted source line. Documented gaps (BACKLOG D3-3, D3-6, P3-025,
P3-052): a real quote about a *different* entity (Sev1 for a Sev3 question) validated a wrong
answer; a claim could echo a sub-question; a number could carry the wrong unit; negation was not
checked; there was no semantic entailment at all.

## Decision
Order of checks per claim (a failure drops the claim; no surviving claim ⇒ refusal):
1. citation id exists for this request; quote located in the cited chunk (unchanged);
2. **claim form**: not a question, not a copy of a router sub-question;
3. numbers present in the quoted source line or the question (unchanged);
4. **unit binding**: each claim number has the unit its source gives that number
   ("2 days" over "within 2 hours" fails); a unit-less source number (unit in the table header)
   is not a mismatch;
5. **entity alignment** for typed families (severity Sev1–5, grade L1–L9, quarter, half,
   office HYD/BLR/PNQ/SIN/LON (+DXB, a false-premise office), support plan tier;
   `data/verification_entities.yaml`): a claim must not answer an asked member with a source
   that is only about other members, unless the claim explicitly names both (then NLI judges);
6. **NLI** (`cross-encoder/nli-deberta-v3-xsmall`, Apache-2.0, INT8 ONNX, pinned revision,
   ~90 MB, local only): premise = the cited source line(s), hypothesis = the claim.
   - contradiction ≥ 0.8 ⇒ drop, **except** when the claim applies a rule to a value taken from
     the question that is absent from the source ("a purchase of INR 3,00,000 is approved by the
     department head" over "Up to 5,00,000 | Approver: department head") — NLI cannot do range
     inclusion; measured false contradiction on Gemini output, P7 screen;
   - **negation flip** (a quote is negated, the claim is not) needs entailment ≥ 0.5, otherwise
     drop; if NLI is unavailable the claim is dropped (fail closed);
   - "neutral" is never a failure signal (table rows are often neutral for NLI models).
NLI can only remove claims; it never rescues a claim a deterministic check dropped, and it runs
after the deterministic checks. If the NLI model is missing or RAM is short, deterministic
checks still run and the answer label states that NLI was unavailable.

## Alternatives considered
- DeBERTa-v3-base NLI (higher accuracy, ~4× slower, ~740 MB): not needed — the xsmall model
  separated the project's negative fixtures cleanly (contradiction 0.93–1.00, entailment 0.99 on
  correct table-row claims) at ~15 ms per pair warm, ~1 s cold load. No bake-off (V4.1 §5).
- NLI as the primary gate (drop on "not entailed"): rejected — table rows and closed-world
  negative answers ("an L4 cannot get an advance; only L1 and L2") are frequently neutral.
- LLM-as-verifier: rejected — non-deterministic, and protected content could not use a hosted
  verifier; local 3B adds 30–60 s.

## Consequences
- Fixes the BACKLOG unit-window limitation in the verifier AND in the evaluation metric
  (`evaluation/metrics._unit_near`: the unit must belong to that number).
- Answers can lose claims that earlier passed; the effect on correctness is measured by replaying
  saved model outputs with the new verifier (`scripts/replay_p7.py`, no model calls).
- Remaining limits: entity families are a curated list (new families need a YAML entry); NLI
  premise is capped at 700 characters around the quote; NLI accuracy on paraphrased policy text
  is unmeasured beyond the dev records (judge + human calibration pending).
