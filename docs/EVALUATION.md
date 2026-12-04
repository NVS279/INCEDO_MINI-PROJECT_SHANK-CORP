# Evaluation — definitions, data splits and current results

## Data splits
| Split | File | Size | Labelled by | Use |
|---|---|---|---|---|
| Phase 1 dev seed | `data/eval/seed_questions_p1.yaml` | 44 cases (31 with gold chunks) | assistant (Claude Code), from `data/facts.yaml`; **not human-reviewed** | development only: tuning is allowed, so scores are optimistic |
| Held-out golden set | — | — | — | Phase 5 (never used for tuning) |

Case categories: table, single_doc, version (incl. as-of and compare), dataset (XLSX/CSV), external,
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
