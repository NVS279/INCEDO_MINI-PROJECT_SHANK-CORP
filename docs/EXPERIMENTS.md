# Experiments leaderboard
One row per experiment. Dev-set rows are optimistic; held-out results start in Phase 5. Details:
`docs/experiments/<id>.md`; sanitized JSON beside it.

| ID | Phase | Variable changed | Dataset | Recall@5 | MRR | Correct | Refusal | Leaks | p50 latency | Peak model RAM | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|
| exp_001 | 1 | baseline (recursive 300/380/30, BGE-small, dense top-5, qwen2.5:3b, answer_v1) | P1 dev seed (44) | 0.984 | 0.896 | 26/31 | 12/12 | 0 | 30.7 s | 3.58 GB | run 4 of 4; earlier runs superseded by fixes (see exp_001.md) |
