# Phase 11A report — premium frontend, branding and UX (2026-12-18)

**Window:** 21:57 → 22:20 IST (timebox 60 min). **ADR:** 0029.
**Scope:** frontend only. No change to RAG, retrieval, generation, verification, authentication, authorisation,
guardrails, evaluation configuration or API contracts. No Phase 10 (multimodal) work.

## 1. Visual and functional changes
| Area | Change |
|---|---|
| Design system | Dark tokens (`#09090B` ink, charcoal surfaces, off-white/muted text, titanium + restrained cyan), shared `.btn/.field/.panel/.chip/.eyebrow/.wordmark`, visible cyan focus ring, reduced-motion kill switch. Local fonts only. |
| Brand reveal | SHANK C_RP → brushed-titanium ring drops, tumbles, bounces (3 px shake), light sweep, crossfades into the O (≈2.2 s), then the WebGL overlay is disposed. Replays only on *New conversation*. Static fallback for reduced motion / no WebGL. |
| Home | Centred wordmark, "How can I help you today, {first name}?", large composer, four suggestion chips (employee-wide policy questions and the user's own department head — nothing restricted). |
| Composer | Auto-growing textarea, Enter / Shift+Enter, round send, Stop while processing, 1000-char counter after 800, no fake media buttons, `extraActions` slot for Phase 10. Moves to the bottom after the first question. |
| Conversation | Compact user bubbles; assistant answers with a titanium mark, outcome chip + one-line hint from `why.reason`, text-only lists/headings/tables, source cards (title · doc id · version · effective · section), data-source cards, Copy and "Why this answer?". |
| Progress | The real SSE stages only (understanding → data → retrieving → generating → verifying, queued = waiting for the model); no simulated tokens. |
| Citations | Right-side drawer with eyebrow + title, provenance panel, verified-quote block, exact vs approximate highlight wording unchanged, cyan page boxes / spans, dark tables with highlighted cited cells. Server re-authorisation unchanged. |
| Sidebar | Collapsible (272 px ↔ 68 px rail, animated), New conversation, history with hover delete, Documents, Control Center only for ops roles (display hint), profile (name, dept, grade, ID), sign out. Mobile: off-canvas drawer with backdrop. |
| Login / persona gate | Branded, single panel, focus/invalid/failure states; no credentials shown. |
| Documents | Same drawer styling; two-column upload form, consistent buttons, lifecycle status chips (published / pending / rejected). All workflows and confirmations unchanged. |
| Control Center | Dark analytics layout: KPI tiles, titanium→cyan bars, tidier tables; same data source (`/api/ops/metrics`), same loading/empty/error states. |

## 2. Components
Added `components/BrandReveal.tsx`, `components/Composer.tsx`. Rewritten presentation: `App.tsx`, `MessageView.tsx`,
`AnswerText.tsx`. Restyled: `SourceViewer.tsx`, `TableCitation.tsx`, `Governance.tsx`, `ControlCenter.tsx`, `index.css`,
`index.html`. `api.ts` unchanged.

## 3. Dependencies
`three@0.187.0` (MIT, runtime, lazily imported) and `@types/three@0.187.0` (dev). No GSAP / R3F (ADR 0029 §3).
Build: main JS 282 kB (86.5 kB gzip); three.js chunks 365 + 384 kB (89 + 102 kB gzip) load only for the reveal; CSS 42 kB.

## 4. Verification
**Component level (vitest, simulated API):** 25 passed (19 existing kept + 6 new in `src/ux.test.tsx`: static
wordmark fallback without WebGL and no leftover canvas; Enter/Shift+Enter/empty-send; Stop and no fake media buttons;
"Not permitted", "Low memory", "Provider quota reached" labels; lists/tables rendered with HTML still inert).
`tsc -b` clean; `vite build` clean.

**Live application level (Playwright, system Edge, real API on 127.0.0.1:8000, `e2e/ux_walkthrough.spec.ts`):** 3/3 passed.
| # | Check | Result |
|---|---|---|
| 1 | Login failure message; sign in; sign out | pass |
| 2 | Empty conversation layout, greeting, suggestions | pass |
| 3 | Reveal: WebGL overlay appears, ring seated in the O (screenshot), overlay removed after ≈2.2 s, O shown | pass |
| 4 | New conversation replays the reveal | pass |
| 5 | Opening history shows the conversation, no reveal, no canvas | pass |
| 6 | Question submission → processing view (real SSE status) → outcome | pass, **but both real-model smoke questions ended "Low memory"** (`resource_unavailable`: local model not admitted, ≈4.7 GB free with Edge + other apps). No live verified *document* answer was produced in this phase. |
| 7 | Stop: "Stopped" note, no answer text | pass |
| 8 | Citation drawer on an existing verified SQL answer from history (re-executed, exact highlight) | pass (no model call) |
| 9 | Role navigation: employee has no Control Center link; an ops account sees it and the dashboard renders recorded data | pass |
| 10 | Documents drawer opens with upload form, queue and submissions | pass (no upload/approval performed live; workflow code unchanged and covered by existing API tests) |
| 11 | Control Center | pass |
| 12 | Mobile 390×844 + `prefers-reduced-motion`: static wordmark, no canvas, nav drawer works | pass |

Simulated vs live: rows 1–12 ran against the live app; the answer *rendering* of document citations with page highlights
was verified only with simulated responses (vitest) in this phase because the local model was not admitted.
The Claude desktop browser pane dropped the session cookie after login (every following call 401), so the walkthrough
used Playwright + Edge; the app's cookie settings were not changed.

## 5. Accessibility and responsive behaviour
Visible focus ring on all controls; dialogs keep `role="dialog"`/`aria-modal` and Escape; outcome chips are text,
not colour-only; progress has screen-reader "done / in progress / pending" prefixes; example chips carry the full
question as accessible name; reduced motion disables all animation and the reveal. Long questions wrap/scroll inside
the composer (220 px cap); answers break long words; tables scroll horizontally. Mobile: off-canvas sidebar, chips wrap.
Contrast: off-white `#EDEDEF` on `#09090B` ≈ 17:1; muted `#A1A1AA` ≈ 7.8:1; subtle `#71717A` ≈ 4.1:1 (used only for
tertiary hints/metadata — below 4.5:1 for small text, listed as a limitation).

## 6. Limitations / deferred (BACKLOG D11A-1…4)
- No live verified document answer during 11A (memory admission refused both smoke questions) — re-check in 11B.
- Citation viewer remains a modal drawer (backdrop), not a docked side panel beside the chat.
- Tertiary text colour `#71717A` is under 4.5:1 for small text.
- Reveal visual quality was checked by screenshot in Edge only; other browsers/GPUs untested.

## 7. Time
21:57 → 22:20 IST by `date` (within the 60-minute timebox). Project check at close: ruff + mypy clean, pytest 638 passed, coverage 83 %; vitest 25 passed.
