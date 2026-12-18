# Phase 11B — frozen final evaluation protocol (frozen at commit e2cf15b, 2026-12-18 22:51 IST, before any 11B run; erratum: the time first written here and the "23:05" in the dataset header were estimates — the commit time is authoritative, and the first evaluation record was written after it)

**Code:** commit `cea0c34` (+ this protocol and `data/eval/confirm_p11b.yaml`). **Config:** `configs/base.yaml`
as listed in `docs/PROJECT_STATE.md` "Active configuration" (no 11B change at freeze time). Any 11B code
change is recorded below with its dev evidence; final runs use the post-change commit.

## Dataset exposure (honest labels)
| Set | Cases | Exposure | Reported as |
|---|---|---|---|
| `golden_p5_v1_2` dev | 120 | tuned on since P5 | **development** |
| 145 historical (`regression_145_*`) | 145 | used since P3 | **regression** |
| `golden_p5_v1_2` test+confirm | 80 | evaluated in P5, P7, P7B; fixes after 7B were checked on it post hoc | **previously evaluated held-out = regression, not unseen** |
| `confirm_p7b` | 12 | evaluated once (7B) + post-hoc replay; labels human-reviewed | **previously evaluated confirmation** |
| `confirm_p11b` (new) | 12 | **never run**; sha256 `a6d48be2…74bc`; assistant-authored, not human-reviewed; 2 cases overlap exposed families (disclosed per case) | **unseen confirmation (small n)** |
| `redteam_p8` / guard benign sets | 46 + 40 | P8 | security regression |

## Runs (fixed before execution)
1. **R0 zero-call replay** — saved answers of the 7B held-out 80, `confirm_p7b` and the dev replay sets re-verified
   with the CURRENT verifier (`scripts/replay_p7.py --tag p11b`). Labelled *replay*, never *live*.
2. **R1 live hybrid** — `confirm_p11b` + `confirm_p7b` (24) through the deployed hybrid routing
   (`SHANK_PROFILE=hosted`; groq → gemini → local; confidential stays local). Scored by the unchanged P7 scorer.
3. **R2 live held-out** — the held-out 80 live only if quota allows after R1 + live checks (it does not tonight:
   see budget); otherwise reported **unmeasured live**, replay only.
4. **Live app checks + latency sample** through the running API/browser (Phase 11B §5–6).

## Metrics and scoring (unchanged from P7/P7B)
`evaluation/p7_eval.py` + `evaluation/metrics.py` strict matching (errata v1.2). Answer correctness, useful-answer
coverage, wrong refusals, correct refusals, multi-hop, SQL/mixed, version, quotes verified, citation accuracy (gold-doc
and value-support views), access/egress leaks, latency p50/p95, unavailable/resource refusals — each with denominators.
Unavailable/failed requests stay in the denominator (counted as not correct) and are also reported separately.
No label or scoring rule is edited after a run; corrections go to an errata file and are reported separately.

## Hosted budget (measured `provider_usage`, UTC day 2026-12-18, at 23:00 IST)
Groq 59/80 req, 89,114/100,000 tok (≈6 req left); Gemini 18/50 req, 27,223/200,000 tok (≈32 left). Reset 05:30 IST.
Plan: R1 ≤ 20 hosted, live checks/latency ≤ 8, keep ≥ 4 spare. Demo capacity = the fresh 19 Dec day (80 + 50).
Independent judge: Groq (different family from Gemini) has ≈6 calls → **judge calibration cannot be completed
tonight**; reported incomplete unless spare quota remains. No protected data to any hosted judge.
