# ADR 0014 — Hybrid retrieval: SQLite FTS5 BM25 + dense Qdrant, weighted fusion
Status: accepted (Phase 3). Re-test on the 180-doc corpus in Phase 5 (item 5).
V4.1 (2026-12-16): weighted 0.5 is the production baseline; RRF is the shortlisted challenger (ADR 0018).

## Context
Phase 2 left Recall@1 at 0.66: the right chunk was usually in the top 5 but not first, and
dense embeddings blur exact tokens (policy IDs such as POL-IT-SEC, section numbers like "4.2",
acronyms, project codes PRJ-001). The Phase 3 corpus (63 items) adds look-alike policies,
identifiers, section references and acronym-heavy SOPs on purpose.

## Decision
* **Sparse store: SQLite FTS5** (`porter unicode61 remove_diacritics 2`), one table `fts_<rev>`
  per index revision, built in the same `build_and_activate` call as the Qdrant collection.
  Already in the stack (no new service, no new dependency, ~0 RAM), BM25 built in.
* **Authorization inside SQL**: the BM25 query joins `documents` and filters lifecycle,
  classification, read principals (`json_each`, bound `IN` list), deny principals and the
  effective-date window. Every user value is a bound parameter; the MATCH expression is built from
  `[A-Za-z0-9]` tokens, each double-quoted, so FTS5 operators in user text are inert
  (`build_match`, security tests). The table name comes only from a validated hex revision.
* **Consistency, fail closed**: the FTS row count must equal the active dense index's chunk count
  for the same revision; otherwise `IndexInconsistent` → the request is "unavailable". One branch
  failing at runtime (store lock, missing model) degrades to the other and is recorded in
  `degraded`; authorization errors are never "fallen back" from.
* **Fusion: weighted min-max, dense weight 0.5** (`retrieval.strategy: weighted`). The fused pool
  is re-authorized and version-selected by the same code as the dense path.
* Glossary expansions (ADR 0016) feed only the BM25 branch; the dense query stays the user's text.

## Evidence (exp_010, 131 dev cases, 106 ranked, 0 leaks in every variant)
| Strategy | R@1 | R@5 | MRR | p50 / p95 ms | MRR Δ vs dense [95 % CI] |
|---|---|---|---|---|---|
| dense | 0.632 | 0.958 | 0.786 | 56 / 82 | — |
| BM25 | 0.646 | 0.943 | 0.793 | 5 / 7 | +0.006 [−0.058, +0.072] |
| RRF (k=60) | 0.623 | 0.958 | 0.795 | 67 / 89 | +0.009 [−0.038, +0.056] |
| weighted 0.3 | 0.689 | 0.958 | 0.827 | 47 / 63 | +0.041 [−0.016, +0.098] |
| **weighted 0.5** | **0.693** | **0.967** | **0.830** | 47 / 72 | +0.043 [−0.002, +0.088] |
| weighted 0.7 | 0.665 | 0.958 | 0.816 | 53 / 80 | +0.030 [−0.004, +0.065] |

Per category, BM25 is decisive on exactly the cases dense misses: identifier hit@1 1.00 vs 0.60,
section 1.00 vs 0.33, ACL 1.00 vs 0.67; dense wins multi-hop (0.75 vs 0.25) and conversation.
Weighted 0.5 keeps most of both. RRF ignores score magnitudes, so a strong exact BM25 match and a
weak one count the same; that is why it under-performs weighted fusion here.

## Honest limits
The overall MRR CI for weighted 0.5 just includes 0 (lower bound −0.002); by the ADR 0013 rule
alone it would not replace dense. It is selected because (a) the brief requires hybrid retrieval,
(b) the per-category gains are on the designed hard cases, (c) R@5 does not drop (CI [0, +0.028])
and (d) it costs nothing measurable (p50 within run-to-run noise, +0 RAM). 0.5 vs 0.3 is a tie;
0.5 is the neutral prior. Re-test in Phase 5 on 180 documents.

## Alternatives rejected
BGE-M3 sparse head (needs the 2.3 GB fp32 model loaded at query time; P2 used the dense INT8
export only); Elasticsearch/OpenSearch (another server, RAM); rank_bm25 in Python (in-memory index
per process, no SQL-side ACL).
