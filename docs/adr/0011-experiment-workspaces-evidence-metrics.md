# ADR 0011 — Isolated experiment workspaces and evidence-level retrieval metrics
Status: accepted (Phase 2)

## Context
Phase 2 compares chunkers, sizes, embedders and prefixes. Re-ingesting production for each variant
would (a) mutate the serving index, (b) mix embedding spaces and (c) repeat OCR. Phase 1 scored a hit
when ANY chunk of the gold document was retrieved — optimistic (98.4 % Recall@5): a 3-chunk policy
is "found" even when the retrieved chunk lacks the answer, and chunkers that make bigger chunks win
for free.

## Decision
1. **Workspace per variant** (`evaluation/workspace.py`): its own SQLite catalog + Qdrant under
   `var/experiments/ws/<key>/`, key = hash(corpus signature, chunker version, embedder, prefix).
   Published documents and their ACLs are copied from production; files are re-parsed through the
   parse cache and the text is checked equal to the production record (drift = error). Embeddings
   come from the shared content-addressed cache. Production is read-only to experiments.
2. **One process per variant** (`evaluation/experiments.py`): peak working set = that variant's RAM;
   the model is released when the process exits; a variant that would truncate input is recorded
   `infeasible` with the reason, never dropped.
3. **Evidence-level metrics** (`evaluation/metrics.py`): a gold reference is (document, exact
   snippet); it is satisfied only when a retrieved chunk of that document contains the whole
   normalised snippet. Recall@k, hit@k, MRR, nDCG@10, plus `gold_coverage` (snippets that survive
   chunking intact) so a chunker that cuts the answer in half is visible.
4. Leaderboard and result tables are generated from the JSON results; numbers are never typed.

## Alternatives
Re-ingest production per variant (unsafe, slow); one long-lived process (RAM of models accumulates,
peak RAM unattributable); document-level metrics (kept for continuity in records, not used to rank);
LLM-judged relevance (needs a model, not deterministic, out of Phase 2 scope).

## Consequences
Evidence metrics are stricter, so Phase 2 numbers are NOT comparable to exp_001; Stage B re-measures
the baseline. Cleanup: `python scripts/tasks.py cleanup --workspaces [--apply]`.
