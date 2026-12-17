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

## Phase 3 — hybrid, reranking, query understanding (63 items, 131-case dev set: P1 v3 + P2 v2 + P3)
Same evidence-level metrics and selection rule; 106 ranked cases. "Before" for Phase 3 = exp_009.
Runner change between exp_009 and exp_010: retrieval-only mode now runs query understanding
(quarters, follow-up rewrite) — the dense row rose from R@5 0.929 to 0.958 for that reason alone.

| Stage | ID | Question | Result |
|---|---|---|---|
| A | exp_009 | Dense baseline on the P3 corpus | R@1 0.591, R@5 0.929, MRR 0.753; 1 version-selection error (not an access leak) |
| B | exp_010 | Dense vs BM25 vs RRF vs weighted 0.3/0.5/0.7 | **weighted 0.5**: MRR 0.830 (+0.043 [−0.002, +0.088]), R@5 0.967; BM25 wins identifier/section; 0 leaks (ADR 0014) |
| C | exp_011 | Rerankers: none / MiniLM-L6 / bge-base / v2-m3 INT8 / v2-m3 fp32 ref | only v2-m3 significant (+0.073 INT8, +0.074 fp32; parity); 9.4 s p50 at pool 20 |
| D | exp_012, 012b | Rerank pool; 256-token pair cap | **v2-m3 INT8 pool 5 + 256 tokens**: MRR 0.895, p50 1.4 s, p95 2.0 s (re-measured 2.3–2.6 s in later runs) (ADR 0015) |
| E | exp_013 | Ablate rewrite / glossary / router | rewrite −0.024 MRR (3 conversation losses, 0 wins); glossary neutral; router-off = rewrite-off |
| F | exp_014 | Fixed vs adaptive, coverage 0 / 0.6 / 0.8 / 1.0 | **not selected**: hit@1 0/106/0, p95 ×2; coverage signal useful for abstention (16/24 refusals vs 3/106 answerable at 0.8) |
| G | exp_015 | End-to-end screening (30 cases, 23 answerable): prompt v1/v2, context optimisation, abstain, top 3/5/8 | retrieval identical (hit@5 1.0); correctness v1 18/23, v2 raw 14/23, **v2 + context opt 18/23** (−5 % tokens vs v2 raw), abstain80 15/23, top3 18/23 (−20 % LLM time), top8 15/23; n.s. everywhere. Failure analysis found 4 verification/relevance defects → fixed with tests; 2 generator errors (`docs/experiments/exp_015_answers_s30_full.md`) |
| — | serving | Retrieval + rerank latency, balanced order A B C C B A, 145 questions × 2, 60 s cool-downs, Ollama stopped | no rerank p95 58 ms; MiniLM pool 10 p95 709 ms; **v2-m3 pool 5 / 256 p95 1775 ms** (max 1912) (`docs/experiments/serving_latency.md`) |
| H | exp_016 | Integrated, full dev (145 = 131 + 14 multi-part, local 3B): before (Phase 2 config) vs selected | correctness 80/120 → **94/120** (+0.117 [+0.033, +0.200] significant, 22 W / 8 L); multi-hop 5/12 → 4/12; refusals 23/24 → 20/24; 0 unauthorized access; R@5 0.946 → 0.958. Gate follow-ups below (`docs/experiments/exp_016_answers_full.md`) |
| I | exp_017 | Multi-hop retrieval re-test, 145 cases (OCR fixed): fixed vs adaptive cov0 / cov60 | all-hops@5 multi-hop 8/12 → **11/12**, multi-part 18/23 → 21/23; R@5 0.958 → 0.971 / 0.979 (cov60 significant); single-query latency unchanged but decomposed questions p95 5.2 s → overall p95 2.0 → 5.1 s (above 2 s budget); answer effect in exp_018 (`configs/experiments/exp_017_multihop_retrieval.yaml`) |
| J | exp_018 | Answer screen, 23 multi-part cases (2×2): list_parts × adaptive cov0 | correct selected 11/23, **+list_parts 13/23** (+0.087 n.s., multi-hop 4→6/12), adaptive 5/23 (**−0.261 significant**, more context → unverifiable merged claims), adaptive + list_parts 12/23 (multi-hop 7/12, retrieval p95 ~5 s); with all hops retrieved multi-hop still ≤ 7/12 → generator/verification bottleneck (`configs/experiments/exp_018_parts_screen.yaml`) |
| K | exp_019 | **Final gate run**, selected config + list_parts, full dev (145), local 3B | correctness **93/120 (77.5 %)**: vs Phase 2 config +0.108 [+0.025, +0.192] significant; vs exp_016 selected −0.008 n.s.; multi-hop 6/12, multi-part 12/23, refusals 21/24, R@5 0.958, retrieval in-run p95 2.77 s, 0 unauthorized access (P3-052 distractor = wrong answer) (`docs/experiments/exp_019_answers_full.md`) |

Multi-query and HyDE were not run (need an LLM call before retrieval; ADR 0016 records the
deferral and its trigger).

## Phase 5 — regression on 180 items, selective challengers (ADR 0020)
- exp_020 / exp_021: Phase 3 baseline on the 145 exposed cases, historical vs revalidated labels:
  R@5 0.917 / 0.919 (P3 0.958), MRR 0.809 (0.893); 22 of 23 rank losses rank a new P5 document
  above the labelled one. Multi-hop all-hops 7/11 → 3/11.
- serving_latency_p5: production reranker p95 2.25 s (> 2 s), MiniLM pool 10 0.81 s.
- exp_024 (dev 120, one variable each): cap 2 per document 9/16 multi-hop, n.s. R@5; adaptive 9/16
  but p95 5.1 s; MiniLM 10/16 but MRR −0.079 (sig.).
- exp_025: cap 2 on the 145 regression: R@5 −0.038 [−0.079, 0.000] → rejected; baseline kept.
- exp_023: held-out test+confirm on the shipped baseline: R@5 0.956, MRR 0.905, 0 leaks (run 1 with
  the cap, before the revert decision: R@5 0.921 — both reported).

## Failed / rejected experiments (kept on purpose)
- fixed_512 / recursive_512 with bge-small: infeasible (no truncation).
- nomic fixed_1024: worse (MRR 0.786, R@5 0.922) — longer chunks dilute the answer.
- parent_child_300, semantic_300: no gain, more chunks / slower build.
- RapidOCR as OCR engine: 7–24 % WER (ADR 0010).
- bge-reranker-base: +0.034 MRR (n.s.) at 6.5 s p50 (exp_011).
- MiniLM-L6 reranker: +0.023 MRR (n.s.); pool size changes only latency (exp_012). Kept as fallback.
- Adaptive / corrective retrieval as default: no hit@1 change, p95 doubled, merge displaced a gold source (exp_014).
- RRF fusion: no gain over dense; weighted fusion better (exp_010).
- Abstain-without-LLM at coverage 0.8: refused 3 answerable cases in a 23-case sample (exp_015).
- Evidence top 8: +46 % prompt tokens, quote verification 23/35, correctness 15/23 (exp_015).
- Per-document reranker-pool cap 2 (P5): fixes multi-hop crowding but drops answers in the 3rd+ chunk of a long document (exp_024/025).
- Bounded adaptive on 180 items (P5): same multi-hop gain as the cap, p95 5.1 s (exp_024).
- MiniLM pool 10 as primary reranker (P5): MRR −0.079, hit@1 −0.101 significant (exp_024); latency fallback only.
- BGE-v2-M3 pool 10 (P5 hardening, exp_026/027): +0.017 R@5 n.s. on historical labels, −0.004 n.s. on adjudicated labels, reranker time ×2. Truncated references were mostly replaced by equivalent evidence.
- Pool 10 for multi_hop/compare intents only (exp_027): no change.
- Bounded decomposition for multi_hop/compare (exp_027/028): multi-hop 5/11 → 7/11 (adjudicated), dev 8/17 → 10/17, no losses, but balanced p95 5.40 s vs 2.20 s → off by default (P7 answer-level test, P9 latency).
- Not run, by diagnosis: RRF (0 fusion losses), BGE-M3 and fixed_256 (3 never-retrieved refs; not embedding/chunking failures).

## Phase 7 (2026-12-17; `docs/experiments/p7/README.md`)
- Hosted screen (12 dev cases, fallback off): Groq gpt-oss-20b 11/12, Gemini 3.1-flash-lite 11/12 → order groq → gemini → local. Not selected: OpenRouter Nemotron (empty content, no `response_format`), Gemma-4-31B:free (upstream 429).
- Prompt answer_v3 vs v2: local 3B 15/20 → 17/20 (+2, 0 lost, +4.6 s p50); Groq 11/12 = 11/12 → v3 selected for all.
- Bounded multi-hop decomposition (8 dev multi-hop, hybrid): 6/8 → 5/8, slower → stays off (P5 retrieval gain did not become answer gain).
- Quote repair: 0/2 rescued on local failures, +25 s → off. Uncovered-part notes: correct answers scored 0.33–0.5 part coverage → off.
- Not run: local 4B/8B challenger (download needs approval; 8B unsafe at measured RAM), Groq gpt-oss-120b (no failure to fix), DeBERTa-base NLI (xsmall separated the fixtures).
