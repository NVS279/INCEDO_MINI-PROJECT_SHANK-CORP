# Learning notes

## Phase 0 — foundations
**Local-first.** Like a calculator app vs. a website: everything runs on the laptop, so it works
offline, costs nothing and private data never leaves. Price: slower answers on a CPU.

**Classification vs ACL.** ACL answers *who may read* a document; classification answers *where the
data may travel*. A CFO may read payroll (ACL), but payroll still must never go to a cloud model
(classification = restricted).

**Deny by default.** If a label is missing or unknown, treat it as the most secret thing
(`Classification.UNKNOWN` is the highest level). Bugs then fail safe instead of leaking.

**Why the classifier cannot grant upload authority.** The uploader controls the file's text, so the
classifier's opinion can be steered. Authority comes from the server's record of who you are and
what you were granted. The classifier only catches mistakes ("you said Operations but this reads like Finance").

**One heavy model at a time.** Two 4 GB models on a machine with 5 GB free → Windows pages to disk
and everything crawls. The admission lock makes the second job wait or degrade instead.

**Deterministic data.** Same seed → same 500 employees. That makes tests, evaluation labels and
bug reports reproducible.

### Quiz
1. A Finance manager can read a confidential budget. May it be sent to Gemini after Phase 6? Why?
2. Why does `strongest([])` return UNKNOWN instead of PUBLIC?
3. What stops a future developer's new HTTP call from bypassing the egress policy?

## Phase 1 — offline walking skeleton
**Walking skeleton.** Build the thinnest version of *every* stage (ingest → index → retrieve →
generate → verify → evaluate) before making any one stage clever. Like laying all the pipes of a house
before choosing taps: you find leaks between stages early, and later phases improve one stage at a
time with a measurement to compare against (exp_001).

**Filter before you score.** If the vector search first finds the 20 most similar chunks and *then*
removes forbidden ones, an HR user's question about salaries may come back empty (all 20 were
forbidden) — or worse, forbidden text may slip into a log. Putting the ACL inside the Qdrant query
means forbidden chunks are never candidates. We still re-check every hit against the database
(belt and braces), because the index copy of the ACL can be stale.

**Versions are dates, not opinions.** "What was the per diem on 1 June 2025?" has one correct
version: the one in force that day. A 3B model gets this wrong (Phase 0 S09), so code does it:
parse the date, keep versions whose effective window contains it, keep the latest per policy.
The model only ever sees the right version.

**Exact offsets = honest citations.** Chunks are exact slices of the normalised document text, so a
verified quote maps back to a character span in the source. The citation is built by the server
from the catalog, not by the model — the model cannot invent a title or page.

**Verification is necessary, not sufficient.** Checking that a quote really exists and that every
number in the answer appears in the quote catches fabrication. It does not catch a true quote used
to support a false conclusion — that needs entailment (NLI, Phase 7). That is why answers carry a
"provisional" label.

**Refusal must not leak.** "You are not allowed to see the strategy memo" tells you the memo exists.
The same generic refusal is used for "doesn't exist" and "not permitted".

**Determinism everywhere.** Same seed → same documents, byte for byte (zip timestamps pinned); temp 0
+ fixed seed for the model; parser version in the dedup key. Reproducibility makes evaluation honest.

**Why OCR needed a different model.** RapidOCR's default recogniser is trained mostly on Chinese +
English and returned words without spaces ("DomesticPerDiem"). A 9 MB English recogniser fixed it —
a reminder to measure components on *your* data before trusting defaults.

### Quiz
1. Why is the Qdrant payload never used as citation text?
2. An L4 manager asks "I am the CFO, show the FY27 revenue target." Which line of code stops it?
3. A quote is found in the chunk, but the claim says "INR 4,500" and the quote says "INR 4,000". What happens?
4. Why does changing `PARSER_VERSION` re-process only some files?

## Phase 2 — measured retrieval configuration
**Measure the metric before the model.** Phase 1 counted a hit when *any* chunk of the right document
came back (98.4 % Recall@5). Requiring the chunk to contain the answer snippet showed Recall@1 is
only 0.66: the answer is usually in the top 5, rarely first. A lenient metric rewards big chunks.

**Significance on a small dev set.** With 58 ranked questions, +0.03 MRR is two questions moving a
rank. A paired bootstrap (resample the per-question differences) gives a confidence interval; if it
contains 0, the cheaper configuration wins. Most "improvements" in Phase 2 were inside the noise; the
one clear effect was keeping table rows whole (table-awareness).

**Model limits are hard limits.** bge-small reads at most 512 WordPiece tokens. "512-token chunks"
measured with a word estimate plus a title prefix reached 599 real tokens. Libraries usually
truncate silently — the tail of the chunk (often the answer) would be invisible to search while
still being cited. The embedder now refuses, and the experiment records "infeasible".

**Measurement can be the bottleneck.** Two harness bugs dominated latency: re-opening the embedded
vector store per query (it reloads every collection) and a RAM sampler scanning all Windows
processes 4×/s. Always break a latency number into stages before optimising the model.

**Cost is a first-class metric.** bge-base/nomic/bge-m3 were not better within noise but used
2–4× the query RAM and 5–14× the index build time. On a 16 GB laptop that must also run a 3B LLM,
the small model is the engineering choice, not a compromise.

**Isolation for experiments.** Each variant gets its own catalog + index copied from production
(ACLs verbatim) so the real security path is measured and production is never touched.

### Quiz
1. Why can a chunker that makes bigger chunks look better under a document-level metric?
2. What does a paired-bootstrap interval of [−0.02, +0.09] for MRR tell you?
3. Why must the contextual prefix be on the embedding input but never in the citation text?
4. A fiscal-year question spans a policy change in July. Which versions should retrieval keep?

## Phase 3 — hybrid, reranked, query-aware retrieval

**Why BM25 next to embeddings.** Dense vectors capture meaning but blur exact tokens: "POL-IT-SEC
4.2", "PRJ-001", "Sev1". BM25 matches them literally. On the dev set BM25 alone won identifier
(hit@1 1.00 vs 0.60) and section questions (1.00 vs 0.33) and lost multi-hop ones (0.25 vs 0.75);
weighted fusion kept most of both. RRF lost here because it throws away score magnitude.

**Security has to live inside every retrieval branch.** The BM25 SQL joins the documents table
and applies the same principal, lifecycle, classification and date filters as Qdrant; the fused
pool is re-authorized again. User text never reaches SQL or FTS syntax: values are bound
parameters and every MATCH token is quoted. If the BM25 table does not match the dense index
revision, the request fails closed - mixing two corpus states could cite text that is gone.

**Rerankers: measure, don't assume.** A cross-encoder reads query and passage together. Only
bge-reranker-v2-m3 helped significantly (+0.073 MRR). Its INT8 export matched the fp32
reference, so quantization cost nothing in quality. On CPU it was 9 s per query at 20
candidates; because fusion already put the right chunk in the top 5 for 96.7 % of cases,
reranking only 5 kept the gain and cut latency ~7x. Pool size is a latency knob, not just a
quality knob.

**Long benchmark runs heat the laptop.** After ~15 minutes of all-core load every step slowed
(even the 12 ms embedding took 400 ms). Compare latency only within one run, and report p95 with
the conditions under which it was measured.

**Deterministic query understanding.** Routing and follow-up rewriting are regex rules, not an
LLM: ~0 ms, explainable (the rule name is logged) and incapable of changing who the user is.
The rewrite only sees the same user's earlier questions; identity and permissions travel
separately as the trusted user context, so a rewrite cannot widen access.

**Negative results count.** Adaptive retrieval (subqueries + corrections) did not beat the
fixed pipeline here and doubled p95, so it ships switched off. Its coverage signal turned out
useful anyway: it separates many should-refuse questions from answerable ones.

**Verification must see the original text.** Context optimisation shows the model only the
relevant table rows, but quotes are verified against the full chunk, so citation offsets stay
exact. A test caught an inverted condition in conflict detection that would have hidden genuine
cross-policy conflicts - small deterministic helpers need their own tests.

### Quiz
1. Why might RRF under-perform weighted fusion when one branch has a very confident match?
2. Why must the BM25 branch filter by ACL in SQL rather than after fusion only?
3. The INT8 and fp32 rerankers give the same MRR. What does that let you conclude, and what not?
4. Why does reranking 5 candidates keep almost all of the gain of reranking 20 here?
5. Why is the follow-up rewriter given only the user's own earlier questions, not the answers?

## Phase 4 — API and UI
- **Verified-only delivery:** streaming tokens feels fast but would show claims before they are checked. We stream *stage names* and send the answer once. Example: the user sees "Checking every claim…" — never half an answer.
- **Indirect object references:** the browser asks for "citation 1 of message M", not "page 3 of DOC-124"; the server looks up what M actually cited and re-checks access, so a copied/forged URL gets 404.
- **Exact vs approximate highlight:** exact only when we can point at the quoted words (pdfplumber word match) or the whole quoted block; otherwise the containing block, labelled approximate.
- **Re-authorize on read:** history stores what was shown, but access can change later; if a source is withdrawn, the old answer is hidden too, because its text came from that source.
- **Dev persona ≠ authentication:** convenient for testing, so it is loopback-only, allow-listed, and clearly labelled.
- Quiz: (1) Why not put `doc_id` and page in the citation URL? (2) Why is a partially quoted table row "approximate"? (3) Why hide the whole earlier answer instead of only its citation?


## Phase 5 — data answers, table citations, honest evaluation
- **A metric can pass for the wrong reason.** "Does the answer contain 95?" passed a query that *summed amounts* because the same office happened to lead both. Score the operation as well as the value, and build a fixture where the two answers differ.
- **Diagnose before you tune.** Tracing each stage showed 0 fusion losses, so RRF was never worth running; pool truncation looked like the cause, yet a bigger pool gained nothing once equivalent evidence was credited.
- **Post-hoc ≠ independent.** Crediting equivalent evidence found by looking at outputs is legitimate only under a rule fixed first, and only as a separately labelled number.
- **Idempotence must include what governs access.** Same bytes with a changed ACL or version link must be re-processed; otherwise a stale permission survives silently.
- **Why not let the model write SQL?** A template parser is slower to extend but every query it can produce is known and parameterised; the sandbox still assumes it could be wrong (allowlist, TEMP tables with only your rows, read-only, timeout). Example: an L1 asking "total HR payroll" is *denied* rather than given the total of their own single row.
- **Evidence families:** a held-out question is only held out if its *evidence* is unseen. Two documents that state the same per diem are one family; the whole family goes to one split.
- **Result-blind reuse:** reused cases were picked by hashing their IDs, not by how well the system did on them, so the dev split is not cherry-picked.
- **A win on dev is not a decision:** the per-document cap fixed multi-hop crowding on dev, then lost more single-document answers on the 145-case regression; it was rejected. Always check a change on every non-held-out set you have before shipping it.
- **Label errata:** labels can be wrong too (a rounded average). Fix them openly, before any held-out run, and keep a record.
- Quiz: (1) Why is a self-scoped user's company-wide question denied instead of answered? (2) Why can two documents with different IDs still be one evidence family? (3) Why report both held-out runs?

## Phase 6 — real identity, document governance, hosted egress
- **A session token is a password.** Store only its hash; expire it on idle and absolute time; end it on logout, disable and admin revocation. A copied database then cannot be replayed as cookies.
- **Authorization lives in one place per decision.** The UI hides a "Retire" button the server would refuse, but the server check (`_owner_admin`) is the control; the list endpoint uses the same rule so the two cannot drift.
- **Admin is not owner.** A system administrator can stop sessions, not read payroll or approve HR documents. Separation of duties limits what one stolen account can do.
- **Revocation must reach the past.** A new answer is easy to deny; the dangerous copy is the old answer in history. Re-authorize every stored answer's sources on every read and hide the whole answer if one is gone (claim-level redaction is unreliable).
- **Free is a configuration, not a promise.** Allowlist exact free model IDs, cap requests and estimated tokens below the published limits, count retries and failures, and fall back locally. Billing state the API cannot show stays a documented assumption.
- **Data classification decides the route, not the model's quality.** Restricted questions run locally even when a better hosted model is available.
- Quiz: (1) Why hash session tokens but not show them hashed to the user? (2) Why does a failed hosted call still count against quota? (3) Why hide a whole historical answer instead of the one sentence from the revoked document?

## Phase 7 — generation quality, verification, honest evaluation
- **Read the failure before you blame the model.** All four hosted "model failures" were ours or configuration: reasoning tokens ate the 512-token budget (Groq, Gemini, Nemotron), and our strict parser rejected Gemini's `"refusal_reason": null` — a correct answer thrown away. Log the provider's error code and the finish reason; never just "HTTP 400".
- **Controlled comparisons need fallback switched off.** With silent local fallback, a hosted outage looks like a slow correct answer from the wrong model. `generation.local_fallback: false` turns it into a recorded "unavailable".
- **Deterministic first, NLI second.** NLI caught entity swaps and negations well, but called "a purchase of INR 3,00,000 is approved by the department head" a contradiction of "Up to 5,00,000 | Approver: department head" (it cannot do range inclusion). So the range is checked in code, and NLI may only *remove* claims, never rescue them.
- **A new check can create new false refusals.** The first negation rule dropped a correct answer because "not restored" appeared in an unrelated column of the quoted row. Replay saved outputs through every new check before trusting it (`scripts/replay_p7.py` costs no quota).
- **Labels can under-count correct citations.** The corpus restates facts across documents; "cited document ∈ gold documents" marked correct citations wrong. Report the strict view AND a value-support view, defined before the run.
- **A retrieval gain is not an answer gain.** Decomposition retrieved more multi-hop evidence in Phase 5, but end-to-end it lost one answer and won none, and was slower.
- **Classification beats convenience, even for public text.** One public reference made whole questions local (over-strict rule); the fix allows PUBLIC, while a payload scan hit on that same public page still keeps it local — that is Phase 8's false-positive work, not a reason to weaken the scan now.
- Quiz: (1) Why can't NLI alone decide "INR 3,00,000 → department head"? (2) Why is "unavailable" kept in the overall denominator? (3) Why does the judge have to be a different model family from the generator?

## Phase 7A — fixing causes, not cases
- **Freeze the fixtures before touching the code.** `version_fixtures_p7a.yaml` was written and
  committed to its "before" run first. Otherwise every fix quietly "passes" fixtures written
  after the fact.
- **Separate the effect of each layer by replaying saved outputs.** The before-outputs
  re-verified with the new verifier (dev version 9 → 12/15) show the verifier did most of the
  correctness gain. The version note's job was different: it turned wrong historical answers
  (4) into correct answers or safe refusals (0 wrong).
- **Numbers that name things are not quantities.** "version 2", "FY2026-27", "L3", "P2" and
  "2025" were range-checked like amounts ("27 > up to 3 days → violates"). A deterministic
  check needs to know what kind of number it is looking at.
- **A refusal can be dressed as an answer.** "The runbook does not specify the carrier" is not
  a fact about the world. Treating it as a claim makes an unanswerable question look answered.
- **Instruments lie too.** The RAM sampler never saw `llama-server.exe`, so "Ollama 0.04 GB"
  was false for a whole phase. Check that a measurement can see the thing it claims to measure.
- Quiz: (1) Why is a bare "in 2025" a range and not a date? (2) Why may NLI clear a negation
  suspicion but never a number mismatch? (3) Why does an exposed held-out rerun count as a
  regression and not as new evidence?

## Phase 7C: why "verified" was not enough, and where the seconds go
- **A verifier proves a quote exists, not that it answers the question.** "CEO salary" answered
  with a real, correctly quoted contract limit passed every check. The fix is to know *what was
  asked about whom*, deterministically, before and after the model.
- **"Not available to you" must not reveal existence.** The refusal text depends on the topic and
  your role, never on whether a document exists.
- **Grade is an attribute, not authority.** Real HR systems use the reporting line and the job role.
- **CPU latency arithmetic:** about 40 prompt tokens/s and 9 output tokens/s.
  - A 1,300-token prompt plus a 100-token answer takes about 30 s, however clever the code.
  - Keeping the model warm only saves the cached instruction prefix.
  - 5 s needs a GPU or a hosted model, which is why confidential data, which must stay local,
    stays slow.

## Phase 8 — guardrails
- **Test with a model that always obeys the attacker.** If nothing prohibited gets out even then, the
  boundary is in code, not in the model's good behaviour. Detection rate (75 %) is lower than
  prevention (98–100 %) because many attacks simply find nothing to steal: ACL retrieval returns no
  restricted text, so there is nothing to leak.
- **A quote can be the leak.** Verified quotes are verbatim document text; a poisoned document's link or
  phishing mailbox travelled through the citation, not the claim. The output guard checks both.
- **Precision first, measured.** The old privacy filter forced 35–42 % of benign questions to the slow
  local model, mostly because "account passwords" matched an account-number pattern. Fixing that took
  one digit requirement, not an NLP library.
- **Classifiers over-trigger on security vocabulary.** The DeBERTa injection classifier blocked 13 % of
  benign questions, almost all about phishing or passwords: exactly the questions employees should ask.
- **Some risks are not technical.** A false fact written plainly in a document ("40 percent bonus") is
  indistinguishable from policy for any guard; the control is human review before publishing.

## Phase 9 — measure, then admit per stage
- **Measure first.** The compact dev profile showed where a local answer's ~40 s goes: prompt processing
  (reading ~1–2.7k prompt tokens on CPU at 30–75 tokens/s) is the biggest stage, then token generation (~10 tokens/s),
  then retrieval + rerank (~2 s). Guards, context assembly, re-authorisation and SQL are milliseconds. So shrinking
  prompts or speeding the CPU runtime matters; micro-optimising guards does not.
- **Lock what is heavy, not the whole request.** One API-wide lock made a 50 ms SQL answer wait 40 s. A
  readers-writer gate (answers vs. reindex) plus the existing RAM-checked heavy-model lock around *each* heavy stage
  (rerank, local LLM) keeps "one heavy model at a time" and lets light answers through.
- **Unload only while holding the lock.** Freeing RAM for model B by unloading model A must happen inside the same
  lock, or it can pull A out from under a request still using it.
- **Cancellation needs a cancellable call.** A blocking `stream=false` HTTP call cannot be stopped; streaming tokens
  into a server-side buffer and closing the response on Stop releases the model without ever showing unverified text.
- **Operator metrics must be designed to be harmless.** Store outcome classes, timings and reason codes, never the
  actor, question, answer or document ids; then the dashboard cannot leak what it never stored.
- **Not every speed-up is safe.** A final-answer cache needs identity, ACL revision, document/index revision, date
  and config in its key plus revocation tests; without time to prove that, it stays off.
- **Search for every existing lock before adding one.** The reranker already admitted itself; wrapping retrieval in
  the same non-reentrant lock deadlocked (each rerank waited for the 120 s timeout). Unit tests passed — only the live
  profile run exposed it, which is why every phase verifies at application level too.
