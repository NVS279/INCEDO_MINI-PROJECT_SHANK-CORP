# Start here — SHANK CORP V4 prompt pack

This is the final implementation instruction pack, **not the implemented application**. It supersedes V2/V3. Extract all files into a clean project directory, preserving paths. If you have existing code, merge instructions after reviewing existing state; do not overwrite working code or reset a repo. Do not put the ZIP itself in the repository. Open Claude Code at the project root and paste the Phase 0 prompt from `PHASE_PROMPTS.md`. No need to create the 180 documents manually or paste the full master into each session.

## Pack contents
- `CLAUDE.md`: concise standing rules loaded by Claude Code.
- `docs/MASTER_PROMPT.md`: business requirements, architecture, acceptance targets, phase map and completion checklist.
- `PHASE_PROMPTS.md`: short kickoff, next phase, resume and gate repair prompts.
- `docs/specs/`: five modular detailed specifications (company/authority, RAG/security, models/runtime/eval, engineering/docs, UI/delivery).
- `docs/phase_plans/`: 14 independent task sheets for 12 numbered phases (Phase 10 split A/B/C).

Claude creates implementation docs and project state during Phase 0; the pack deliberately does not contain fabricated phase reports, benchmarks or code. Each phase has required tasks, tests and completion gate; each feature is documented as built, with ADRs, learning notes and reproducible evidence. Fresh session per phase; short state file carries context, spec sections read on demand, scripted bulk generation and resumable experiments reduce token consumption. No guarantee of a specific subscription token budget.

## Decisions incorporated
| Decision | Where |
|---|---|
| Local-first DB/model hosting; cloud optional, Vercel frontend candidate | master §2, spec 05 E, P0/P11 |
| Gemini/Groq/OpenRouter/Ollama, privacy-aware opt-in, no replay | spec 03 C, P0/P6/P7/P9 |
| Measured model selection, lightweight vs heavy reference, simplified RAM lock | spec 03 A/B/E, P0/P2/P3/P7 |
| 500 employees, 8 departments, L1–L5, special admins and scoped roles | spec 01 A/B, P0/P6 |
| Services→Finance upload rejection/quarantine, joint approvals, lifecycle | spec 01 C, P1/P5/P6/P8 |
| 180 consistent mixed corpus, 20→60→180, 200 golden Qs | spec 01 D, 03 D, P1–P5/P7 |
| Hybrid/adaptive RAG, safe SQL, claim verification, exact citations | spec 02, P1–P7 |
| Layered guards, no-leak gates, PII, red-team ≥100 | spec 02 E, 03 D, P6/P8 |
| Control Center, actual traces, quota/fallback/cache | spec 05 B, 03 C, P9 |
| Attachments core, vision/voice stretch, premium 3D reveal | spec 05 C/D, P10/P11 |
| Parallel documentation and token efficiency | spec 04, CLAUDE.md, all phase plans |

## Open decisions and assumptions
Exact model IDs/versions, current free-tier quotas/terms, licenses, memory fit, benchmark results and public hosting feasibility are **not verified by this pack**; Phase 0 and subsequent experiments must establish them. Public URL requirement is unresolved. Finance hierarchy is as agreed; other grade counts, owner corpus allocation, Operations & Services canonical naming, split ratio and independent review delegation are proposed design defaults chosen to make the project coherent and secure. The existing Claude subscription is separate from zero incremental project spend. No billing details or paid API use. No actual app implementation or package installation performed by creating these files. Security gates cannot be waived; quality/latency shortfalls must be disclosed. Local-first does not mean all generation is necessarily offline: approved hosted inference is optional after Phase 6, only for eligible data.
