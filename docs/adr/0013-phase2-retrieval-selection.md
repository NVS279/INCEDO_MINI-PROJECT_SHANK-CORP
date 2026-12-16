# ADR 0013 — Phase 2 retrieval configuration: keep recursive 300 + bge-small + contextual prefix
Status: accepted (Phase 2). Revisit on the P3 corpus (~60 docs) with a larger dev set.
V4.1 (2026-12-16): candidates still pending larger-corpus re-evaluation are now *deferred comparisons*; only the shortlisted challengers (fixed 256, BGE-M3 INT8) are run, and only on a material issue (ADR 0018).

## Context
Phase 2 compared four chunkers (fixed+overlap, recursive, heading-aware parent-child, semantic),
sizes 256/512/1024, four embedders (bge-small, bge-base, nomic v1.5, bge-m3 INT8) and the
contextual prefix, in stages B–H (docs/EXPERIMENTS.md), on 40 documents and 76 dev cases with
evidence-level metrics and paired-bootstrap significance (ADR 0011).

## Decision
| Setting | Value | Evidence |
|---|---|---|
| Chunker | `recursive` 300/380/30, table-aware | No chunker significantly better (exp_003/004); best Recall@5 (0.991); best end-to-end (exp_008) |
| Table-aware processing | on for every chunker | Only significant Phase 2 effect: off ⇒ Recall@5 −0.112, CI excludes 0 (exp_003) |
| Embedder | `BAAI/bge-small-en-v1.5` (INT8, 384-d) | Others within noise (exp_005); 2–4× less query RAM, 5–14× faster index build |
| Contextual prefix | on (embedding input only) | +0.044 MRR on both chunkers, consistent direction (exp_006); zero query cost |
| Chunk size | ~300 (target) / 380 (cap) | 256 not better; 512 infeasible on bge-small (no truncation); 512/1024 with 8192-token models not better (exp_004/007) |
| Parent-child | not used; `retrieval/parent.py` kept, tested, not wired | No gain, more chunks |

Selection rule (decided before the runs): a candidate replaces the baseline only when its paired
95 % CI excludes 0 on the primary metric and its cost fits the laptop; ties go to the cheaper
configuration. Not picked on reputation (bge-m3) nor on a marginal mean (fixed_256, bge-base).

## Consequences
Production keeps the Phase 1 retrieval index settings; Phase 2's production changes are OCR
(ADR 0010), FY ranges (ADR 0012) and corpus expansion. Challengers to re-test in P3: fixed_256
chunks, bge-base/nomic. Known weakness: Recall@1 0.66 — the right chunk is usually in the top 5
but not first → hybrid BM25 + reranking (P3) is the next lever, not a bigger embedder.
