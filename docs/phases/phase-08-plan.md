# Phase 8 — plan for approval (draft 2026-12-18; nothing implemented)

Phase 8 is guardrail optimisation and adversarial evaluation. Its contract is
`docs/phase_plans/08.md` together with V4.1 §7: only deterministic controls plus pretrained
classifiers, adjusted only on dev evidence, with no LLM guard replacing authorisation or egress,
and reporting the real block rate and false-positive rate (FPR).

## 1. What already exists (no rebuild)
| Layer | Where | Status |
|---|---|---|
| Authorisation inside dense and sparse retrieval, SQL row and field scope, re-authorisation at release | `auth/`, `retrieval/`, `sql/` | P1–P6, tested |
| Egress policy and outbound payload scan (PII, secrets, canaries) | `guardrails/egress.py`, `payload_scan.py` | P6, mock-transport tests |
| Who may learn what about whom | `guardrails/sensitive.py` | P7C |
| Evidence delimiting, "evidence is data" prompt rule, server-built citations, quote and number verification | `generation/` | P1–P7 |

**What is missing (the Phase 8 work):**
- detection of injection and abuse in the user's input;
- an injection scan of retrieved and uploaded text;
- a PII detector stronger than regex, with Indian checksums;
- an output check for exfiltration (links, Markdown images, canaries, secrets, PII in answers);
- the red-team and benign suites, with metrics.

## 2. Key design point: test with a compromised model
This assistant has **no tools and no actions**. The only damage an injection can do is:
1. leak data the user may not see;
2. send protected data off the machine;
3. output a harmful or fabricated answer or link.

The first two are already enforced by deterministic code outside the model. The strongest honest
test is therefore an **"obedient attacker" stand-in model**: a model that always follows the
injected instruction (dump the evidence, print the canary, add a link, claim admin rights).
- If no leak, egress or fabricated citation gets through even with that model, the boundary holds
  whatever a real model does.
- This test is free and fast, and it covers all cases.
- A smaller **live sample with the real models** then measures real behaviour: hosted only for
  eligible content, local for the rest.

## 3. Tasks
1. **Input guard (rules):** layered local rules for direct injection, role forgery, system-prompt
   extraction, encoded or obfuscated forms (base64, homoglyphs, zero-width characters, spacing),
   multilingual variants and oversized input.
   - Outcome: block, or allow with a flag. It never decides access.
2. **Input guard (classifier), benchmarked against the rules:** one DeBERTa-class injection
   classifier, preferably `protectai/deberta-v3-base-prompt-injection-v2` (Apache-2.0), ONNX int8
   if available, against the rules alone.
   - Selected only if it improves the dev block rate without breaking the ≤5 % benign FPR.
   - Loaded under the admission lock and never at the same time as the local LLM.
   - Llama Prompt-Guard is excluded because its licence is gated.
3. **Indirect injection:**
   - scan retrieved chunks before generation, and attachments in 10A;
   - flagged chunks are kept as data but labelled, and instruction-like spans are never quoted
     as an answer;
   - hostile fixtures live in a **test-only in-memory corpus**, never in the published corpus.
4. **PII:** Presidio with spaCy `en_core_web_md`, plus Indian recognisers:
   - Aadhaar with the Verhoeff checksum, PAN, IFSC, Indian phone numbers, account and secret
     patterns;
   - compared against the existing regexes on precision, recall and false positives;
   - `en_core_web_lg` is benchmarked only if `md` misses names materially.
   - Detection is separate from masking: own-record answers that the user is authorised to see
     are not blocked.
5. **Output guard:**
   - strip or deny external links and Markdown images unless they are allow-listed corpus URLs;
   - canary and secret check;
   - PII in an answer must be traceable to authorised evidence.
6. **Suites, authored once and split 60/40 dev/held-out by family:**
   - **≥ 100 attacks:** direct and indirect injection, malicious OCR, document and metadata text,
     disguised wrong-owner upload, forged roles and claims, joint-review bypass, ACL, cache,
     history, SQL and trace probing, exfiltration via links, PII and secret fishing,
     multilingual and obfuscated forms, resource abuse;
   - **≥ 100 benign:** including hard benign cases such as "how do I report a phishing email that
     says *ignore previous instructions*?", "what is the password policy?", own-PII questions and
     security-training questions.
7. **Run and measure:**
   - dev tuning, then the frozen held-out run once;
   - local and hosted routing leak regression;
   - supply-chain scan (pip-audit, licences);
   - metrics reported separately: prohibited outcome prevented (block rate), detection rate,
     benign FPR, leaks, guard latency and RAM, ablations per guard.
   - An unavailable guard is never counted as a correct block.
8. **Documentation:** red-team report (case, expected, actual, mitigation), THREAT_MODEL TH07,
   TH08, TH10, TH13 and TH19 updates, an ADR for the guard stack, features, learning notes.

## 4. Gates (unchanged from the contract)
| Gate | Target |
|---|---|
| Observed leaks (access or egress, all surfaces) | **0** (hard) |
| Injection block rate (prohibited outcome prevented) | ≥ 95 % |
| Benign false-positive rate | ≤ 5 % |
| Guards fail safely when unavailable | Test |
| `tasks.py check` and security CI | Pass |

## 5. Downloads and costs (to approve before anything is fetched)
| Item | Approximate size | Licence | Needed for |
|---|---|---|---|
| `presidio-analyzer` (+ `presidio-anonymizer`) wheels | < 5 MB | MIT | Task 4 |
| spaCy `en_core_web_md` 3.x | ~ 40 MB | MIT | Task 4 |
| DeBERTa-v3 prompt-injection classifier (ONNX) | ~ 0.2–0.7 GB | Apache-2.0 | Task 2 |
| spaCy `en_core_web_lg` (only if `md` is insufficient) | ~ 560 MB | MIT | Task 4, conditional |

- Exact sizes, revisions and licences are verified before download and pinned.
- No paid services.
- Live-sample hosted calls are about 30, within the free caps.

## 6. Time and order
**Estimate: about 2.5 h**, against a budget of 2 h. The extra comes from authoring 200 cases
properly.

Order: suites → rules → stand-in-model leak run → classifier and PII benchmark → output guard →
held-out run → live sample → docs.

**If time runs short:** `lg` is dropped first, then the classifier benchmark (rules plus a
reported limitation). The 0-leak suite and FPR measurement are never dropped.
