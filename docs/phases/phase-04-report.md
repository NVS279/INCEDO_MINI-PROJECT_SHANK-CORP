# Phase 4 report — Local API, React UI and precise citations
Status: **gate reached 2026-12-16; awaiting user approval.** Plan `docs/phase_plans/04.md` + V4.1 §7.
Elapsed ≈ 0.8 h of the 2 h budget (incl. V4.1/Phase 3 documentation ≈ 0.15 h).

## Delivered vs plan
| Plan item | Delivered |
|---|---|
| 1 Package setup, React/Vite/TS/Tailwind, ADR, chat, typed SSE progress / verified answer, cancel, states, isolated dev identities | ✅ F4.1, F4.4, F4.5; ADR 0019; stack pinned in `frontend/package.json` (0 npm vulnerabilities) |
| 2 Citation server: quote, version, locators, page boxes; exact vs approximate; DOCX/HTML/PPTX/sheet locations; reauthorize every view/copied URL; SQL contract | ✅ F4.2; server-rendered PNG instead of PDF.js (ADR 0019 §4); `SqlCitationContract` reserved |
| 3 Owner-scoped history, reauthorize sources, follow-ups, safe "why" panel, sanitized output, keyboard/responsive | ✅ F4.3, F4.5 |
| 4 Playwright/API tests: highlight, IDOR, unauthorized source, revoke, error/cancel, mobile/keyboard; API docs | ✅ tests below; `docs/API.md`. Screenshots not committed (deferred to P11 demo capture) |

## Tests and measured results
- `python scripts/tasks.py check`: ruff clean, mypy --strict clean (104 files), **250 passed** (P3: 231), coverage **84 %** (P3: 83 %); new modules: api/app 88 %, history 98 %, dev_sessions 96 %, citations/resolver 87 %, api/server 0 % (wiring; exercised by the live run). 1 warning: StarletteDeprecationWarning (test client).
- Frontend: `npm --prefix frontend run test` **7 passed** (vitest); `tsc -b` clean; build 237 kB JS (74 kB gzip).
- **Live end-to-end (real app, qwen2.5:3b via Ollama, active index `chunks_5448ea9418ed`)**: Playwright on system Edge, desktop **2/2** and mobile (Pixel 7) **2/2**: persona → example question → stage progress → "Verified answer" → keyboard-opened citation → dialog with highlight → Esc; copied citation URL: no session 401, other persona 404.
- Manual check in the browser pane: L3 per diem answer, citation highlighted exactly on the "L3 | INR 4,000" row of DOC-085 page 1; L1 employee asking about restricted HR leave data → generic refusal; Stop → "Stopped", server stored only the user turn.
- Live latency (15 requests each, same machine, LLM unloaded): citation resolve p50 **5.2 ms** / p95 5.5 ms; page PNG p50 **81 ms** / p95 87 ms (184 kB); history p50 3.5 ms. Answer end-to-end 39–47 s (2 live answers; CPU 3B model — Phase 3 p50/p95 37/67 s). Free RAM before the run 6.3 GB.
- No retrieval/generation configuration changed; Phase 3 quality metrics unchanged (D3-1…D3-7 still open).

## Security / privacy review
Authorization unchanged and still in retrieval; the API adds owner scoping, per-view `can_read`, identical 404s, CSRF guard, CSP/security headers, no-store caching, plain-text rendering, loopback-only dev identities (THREAT_MODEL TH-W1…W6). No egress added (UI has no external assets). Residual: dev personas are not authentication; no rate limiting; cancel does not abort the in-flight model call.

## Limitations / debt
Approximate highlights for scans and partially quoted table rows; dev sessions in memory; one answer at a time (queue of 4) on CPU; minimal styling (premium UI is P11); audit records cancelled asks but not citation views (P9 traces). See BACKLOG "Phase 4 follow-ups".

## Remaining budget (V4.1)
Used ≈ 0.8 h of 20 h → ≈ 19.2 h left; Phase 4 under budget by ≈ 1.2 h, added to contingency (now ≈ 2.7 h).

## Learning
See `docs/LEARNING_NOTES.md` → Phase 4 (5 points, 3 quiz questions).

## Reproduce
```
python scripts/tasks.py check
python scripts/tasks.py ui-test
python scripts/tasks.py ui-build
# Git Bash: start Ollama per RUNBOOK, then
python scripts/tasks.py run          # http://127.0.0.1:8000
npm --prefix frontend run e2e        # while the app runs
```

## Next
Phase 5 (corpus to 180, golden 200, secure NL→SQL, baseline retrieval regression) after explicit `APPROVED, begin Phase 5`.
