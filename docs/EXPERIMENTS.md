# Experiments
One-variable experiments, staged (no Cartesian product). Numbers in tables come from code:
`docs/experiments/LEADERBOARD.md` (all full-dev retrieval rows) and `docs/experiments/exp_NNN.md`
(per experiment: results, per-category, paired significance, conclusion). Raw per-case records are
in `var/experiments/<id>/` (git-ignored). Dev-set rows are optimistic; held-out results start in P5.

## How to read a row (Phase 2 metrics, ADR 0011)
- **Evidence-level**: a gold reference is (document, exact snippet); it counts only if a retrieved
  chunk of that document contains the whole snippet. Phase 1 counted any chunk of the document, so
  Phase 1 and Phase 2 numbers are not comparable (exp_001 98.4 % R@5 vs exp_002 99.1 % R@5 but
  R@1 0.66 under the stricter rule).
- **Significance**: 58 ranked cases ⇒ one question moving one rank ≈ 0.01–0.02 MRR. A candidate
  must beat the reference with a paired-bootstrap 95 % CI that excludes 0 (`evaluation/compare.py`),
  otherwise the cheaper configuration wins. Small categories (acl n=2, ocr n=1) are anecdotal.
- **Latency**: warm retrieval = embed + search + re-authorization (one long-lived store client).
  Identical configurations measured 15–34 ms p50 in different runs on this laptop → compare latency
  within a run only. **RAM**: process peak working set; query RAM from a run on a cached index,
  build RAM separately (workspace manifest).

## Phase 1
| ID | Variable | Dataset | Recall@5 | MRR | Correct | Refusal | Leaks | p50 answer | Peak model RAM |
|---|---|---|---|---|---|---|---|---|---|
| exp_001 | baseline (recursive 300/380/30, BGE-small, top-5, qwen2.5:3b, answer_v1) | P1 dev (44), doc-level | 0.984 | 0.896 | 26/31 | 12/12 | 0 | 30.7 s | 3.58 GB |

## Phase 2 — staged retrieval experiments (40 docs, 76-case dev set v2 = seed_questions_p1 v2 + dev_p2)
| Stage | ID | Question | Result (details in the report) |
|---|---|---|---|
| A | exp_001 | Phase 1 baseline | reused; not comparable (doc-level metric, 20 docs) |
| B | exp_002 | Baseline on expanded corpus | R@1 0.664, R@5 0.991, MRR 0.816, 0 leaks — the reference |
| C | exp_003 | Four chunkers (~300 tokens) | no significant winner; fixed best on tables; **table-awareness significant** (off: R@5 −0.112) |
| D | exp_004 | Sizes 256 / 512 | 512 **infeasible** on bge-small (inputs to 599 tokens refused); fixed_256 best mean (MRR 0.848, n.s.) |
| E | exp_005 | Four embedders on fixed_256 | quality within 1–2 questions (n.s.); query RAM 0.29 / 0.33 / 0.66 / 1.22 GB |
| F | exp_006 | Contextual prefix on/off | +0.044 MRR on both chunkers (consistent, n.s. individually) → kept on |
| G | exp_007 | Interactions | chunker ranking holds with bge-base; 512/1024 chunks with 8192-token models do not help |
| H | exp_008 | Baseline vs challenger, retrieval + 30-case end-to-end | see `docs/experiments/exp_008.md` |

Screening runs (`--sample N`, `*_s15_*`, `*_s25_*`) were used only to catch harness bugs and are
excluded from the leaderboard. Two measurement bugs were found and fixed before the final runs:
the store was re-opened per query (p50 150–950 ms) and the RAM sampler walked the Windows process
list every 250 ms (p95 spikes 300–600 ms); all reported rows were re-run after the fixes.

## Failed / rejected experiments (kept on purpose)
- fixed_512 / recursive_512 with bge-small: infeasible (no truncation).
- nomic fixed_1024: worse (MRR 0.786, R@5 0.922) — longer chunks dilute the answer.
- parent_child_300, semantic_300: no gain, more chunks / slower build.
- RapidOCR as OCR engine: 7–24 % WER (ADR 0010).
