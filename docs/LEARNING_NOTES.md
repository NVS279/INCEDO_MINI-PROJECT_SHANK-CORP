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
