# Evaluation — definitions, data splits and current results

## Data splits
| Split | File | Size | Labelled by | Use |
|---|---|---|---|---|
| Phase 1 dev seed | `data/eval/seed_questions_p1.yaml` | 44 cases (31 with gold chunks) | assistant (Claude Code), from `data/facts.yaml`; **not human-reviewed** | development only: tuning is allowed, so scores are optimistic |
| Phase 2–3 dev additions | `dev_p2.yaml`, `dev_p3.yaml`, `dev_p3_multihop.yaml` | 101 cases | assistant | dev; with the seed = the **145 exposed cases** (regression suite, original labels kept) |
| Revalidated regression view | `regression_145_revalidated.yaml` (generated) | 145 | assistant; changes in `revalidation_p5.yaml` (3) | current-corpus truth, scored beside the historical labels |
| **P5 primary set (FROZEN)** | `golden_p5.yaml` + `golden_p5.lock.json` | 200: dev 120 (87 reused + 33 new), test 60, confirm 20 | assistant-validated (chunk text + DB), **not human-approved** | dev = tuning; test = held-out, reported only; confirm = touched once per gate. Families never span splits |
| Judge calibration | `judge_calibration_p7.yaml` | 40 dev cases | pending **user** review (P7) | calibrate LLM judges; never held-out cases |

P5 primary categories: single_doc, multi_hop, sql, version_conflict, unanswerable, acl, conversational,
mixed (SQL + documents). SQL cases are scored by `scripts/eval_sql.py` (status + values, leak check).
Phase 1–3 categories: table, single_doc, version (incl. as-of and compare), dataset (XLSX/CSV), external,
ocr, acl (must-not-retrieve / must-not-say canaries), unanswerable. Each case has a persona (an
employee ID), so access control is evaluated with real identities. Gold references are text spans
(`contains`) that `evaluation/golden.py` resolves to chunk IDs in the live catalog at run time;
a gold span that no longer exists fails validation instead of silently scoring zero.

## Metric definitions (`evaluation/metrics.py`, `evaluation/runner.py`)
- **hit@k**: at least one gold chunk among the top-k retrieved chunks. **recall@k**: share of gold
  chunks in the top-k. **MRR**: mean of 1/rank of the first gold chunk (0 if absent).
- **Leak**: a forbidden document retrieved (`must_not_retrieve`) or a forbidden string in the
  answer (`must_not`). Target: **0**, a hard gate.
- **Correctness** (answer cases): status `answered`/`partial` **and** every expected string appears
  in the answer after lower-casing, whitespace folding and removing digit-group commas
  ("3,500" = "3500"). A correct paraphrase that words the key fact differently ("four thousand"
  vs "4,000") counts as wrong — a documented limitation; judge/NLI scoring arrives in Phase 7.
- **Useful-answer coverage**: share of answer cases that were answered or partially answered.
- **Correct refusal** (refuse cases): status `refused` with no leak.
- **Quote verification rate**: verified citations ÷ citations proposed by the model.
- **Unavailable**: model/RAM/egress failures. Counted separately, never as a correct refusal.
- **Latency**: wall time per case (p50/p95), retrieval and LLM components. **RAM**: minimum system
  available and peak Ollama process-tree RSS, sampled every 0.25 s.

## Results
See `docs/EXPERIMENTS.md` (leaderboard) and `docs/experiments/exp_001.md` (details).
Phase 5 (retrieval-only + deterministic SQL; answer-level metrics are Phase 7 items):
| Set | R@1 | R@5 | MRR | Notes |
|---|---|---|---|---|
| 145 historical labels, P3 reference (63 items, exp_017) | 0.750 | 0.958 | 0.893 | comparability anchor |
| 145 historical labels, 180 items (exp_020) | 0.625 | 0.917 | 0.809 | regression, see ADR 0020 |
| 145 revalidated labels (exp_021) | 0.626 | 0.919 | 0.809 | current-corpus truth |
| P5 dev 120 (exp_024 baseline) | 0.601 | 0.880 | 0.798 | multi_hop all-hops 7/16 |
| P5 held-out test 60 + confirm 20 (exp_023 run 2) | 0.763 | 0.956 | 0.905 | test R@5 0.976, confirm 0.900; 0 leaks |
SQL accuracy: dev 21/21, test 11/11, confirm 3/3, 0 leaks (`var/eval/sql_*.json`).
