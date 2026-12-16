# ADR 0015 — Reranker: bge-reranker-v2-m3 INT8, pool 5, 256-token pairs, kept resident
Status: accepted (Phase 3). Re-test on the 180-doc corpus (Phase 5 item 5).
V4.1 (2026-12-16): bge-reranker-v2-m3 INT8 pool 5 is the baseline; MiniLM is the shortlisted challenger for the p95-under-contention deferral D3-4 (P9) (ADR 0018).

## Context
After hybrid retrieval (ADR 0014) the right chunk is in the top 5 for 96.7 % of ranked dev cases
but first for only 69 %. A cross-encoder reads query and passage together and is the standard
lever for that gap. Budget (Phase 3 gate): retrieval + rerank p95 ≤ 2 s on this CPU-only laptop,
one heavy model at a time, no model downloads at query time.

## Candidates (spec 03-A) — exp_011, pool 20, 131 dev cases (106 ranked), 0 leaks everywhere
| Reranker | Disk | MRR | Δ MRR vs none [95 % CI] | p50 / p95 | Peak RAM |
|---|---|---|---|---|---|
| none (weighted fusion) | — | 0.830 | — | 0.06 / 0.09 s | 0.30 GB |
| ms-marco-MiniLM-L-6-v2 | 92 MB | 0.852 | +0.023 [−0.025, +0.069] | 1.1 / 1.6 s | 0.80 GB |
| bge-reranker-base | 1.1 GB | 0.863 | +0.034 [−0.004, +0.074] | 6.5 / 51 s | 2.05 GB |
| bge-reranker-v2-m3 INT8 | 590 MB | 0.903 | **+0.073 [+0.036, +0.114]** | 9.4 / 57 s | 1.73 GB |
| bge-reranker-v2-m3 fp32 (reference) | 2.3 GB | 0.904 | **+0.074 [+0.040, +0.113]** | 19.5 / 30 s | 2.39 GB |

INT8 is at parity with the fp32 reference (same R@1/R@5, MRR −0.001), so the light export is
used and fp32 stays a reference only.

## Making v2-m3 fit the budget (exp_012, exp_012b)
* The fused top 5 already holds the right chunk in 96.7 % of cases, so reranking **5** candidates
  keeps the gain: MRR 0.903 (pool 20 → 5), p50 9.4 → 1.4 s, but p95 3.3 s.
* Capping each pair at **256 tokens** (`reranking.max_length`): MRR 0.895 (−0.007 vs uncapped,
  CI [−0.021, 0], one hit@1 lost), **p50 1.42 s, p95 2.00 s**, peak 1.30 GB. Pool 3 misses the
  budget at p95 (2.27 s) and does not gain quality.
* MiniLM pool size changes latency only (pool 10: MRR 0.853, p95 1.1 s); it remains the fallback
  if the laptop cannot hold the larger model.

## Decision
`reranking: {name: fastembed, model: BAAI/bge-reranker-v2-m3-int8, max_candidates: 5,
max_length: 256}`; ONNX Runtime picks threads (all cores: −30 % latency vs 4 threads, measured).
* **Resident**: load costs 2.5 s and +0.87 GB RSS, so it stays loaded between requests. Before LLM
  admission the answer service checks free RAM; if it is below LLM estimate + reserve it unloads
  the reranker first (next query reloads, +2.5 s) instead of refusing the answer.
* **Admission**: every scoring call runs under `HeavyModelLock`; never concurrent with the LLM.
* **Local files only** (`local_files_only=True`); revisions pinned in `configs/rerankers.yaml`
  and checked by `tasks.py fetch-models --rerankers`.
* **Fallback**: a missing/broken model returns the fused order with `rerank_unavailable` in
  `degraded` (test); scores are never invented.
* The cross-encoder reads `title > section` + chunk text; the 256-token cap affects only scoring,
  never the cited text.

## Measured limitations
* p95 is exactly at the budget: no margin. Sustained all-core load slowed every step ~15 min into
  long runs (embedding 12 → 400 ms; consistent with thermal throttling); bge-base / v2-m3 tails
  of 50–90 s came from those periods. One fp32 case spans an idle sleep (3459 s, artefact).
* The 256-token cap reads only the start of the longest chunks (≤ 381 tokens + title).
* Latency of identical configurations varies between runs; compare within one run (P9 re-measures).
