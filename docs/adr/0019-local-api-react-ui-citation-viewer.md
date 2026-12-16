# ADR 0019 — Local FastAPI + React UI, verified-only SSE delivery, server-side citation viewer
Status: accepted (Phase 4, 2026-12-16). Spec 02-C, 05-A; V4.1 §7 (no framework comparisons).

## Context
Phase 4 must put the existing offline RAG pipeline behind an API and a usable UI without leaking
unverified text, without trusting browser-supplied document references, and before real login (P6).

## Decisions and alternatives
1. **API: FastAPI + Uvicorn** in one process that owns the embedded Qdrant client (`keep_open`).
   Alt: Flask (no native async SSE/typed contracts); Starlette only (more hand-written validation).
   FastAPI is the spec's default; Pydantic is already the config/contract library.
2. **Delivery: SSE with stage-only progress + one final verified `answer` event.** Alt: token
   streaming (shows unverified claims — forbidden by spec 02-C); polling (more requests, worse UX).
   `progress` carries only a stage name from `AnswerService.ask(progress=…)`; the hook can raise to
   cancel cooperatively between stages (an in-flight Ollama call is not interrupted; its result is
   discarded). One answer at a time process-wide (`threading.Lock`) + bounded queue (`max_queue`).
3. **Citation addressing by (message_id, number)**, resolved from the server-stored span. Alt:
   `doc_id`+`page` in the URL (forgeable, IDOR-prone). Every view re-runs `can_read`; missing and
   forbidden give the same 404.
4. **Highlighting: server-rendered page PNG (pypdfium2) + overlay boxes** instead of PDF.js. Alt:
   PDF.js (ships the whole PDF to the browser incl. pages not cited, bigger bundle, worker/CSP
   setup). Boxes from the parse cache: pdfplumber word match inside the verified block = **exact**;
   whole block quoted = exact; partial OCR line / table row / unmatched / cache missing =
   **approximate** (containing block, labelled). Non-PDF formats: exact character span in extracted
   text with location (paragraph, sheet/row, slide, lines, section). Never re-OCR at view time.
5. **Dev personas, not auth:** opaque random server-side token in an httpOnly SameSite=Strict cookie
   (path `/api`), allow-listed synthetic personas, identity re-resolved every request, refused unless
   bound to loopback; UI banner says "not production sign-in". CSRF: custom `X-Shank-Client`
   header + origin check on writes. P6 replaces this with Argon2id login/sessions.
6. **History:** SQLite tables (migration 0003), owner-scoped queries; stored = what was shown;
   every read re-authorizes cited docs and hides the whole answer if any source is gone; retention
   purge (30 days). Follow-ups pass only the same user's earlier questions (never answers).
7. **Frontend:** React 19 + Vite 8 + TypeScript 5.9 + Tailwind 4 (spec stack; no shadcn yet — not
   needed for the minimal UI). Answer text rendered as plain text; `[n]` → buttons; no Markdown/HTML,
   so model links/images cannot render. Vitest + Testing Library; Playwright with the system Edge
   channel (no browser download).

## Consequences
+ Live query → verified answer → clickable citation → mapped highlight works on the real app.
− Cancel cannot abort an in-flight CPU generation (lock held until it returns, ~30–60 s).
− Approximate highlights for scans and partially quoted table rows (honestly labelled).
− Dev sessions are in-memory (lost on restart); no rate limiting until P6.

## How to change / retest
Endpoints: `api/app.py` + `api/schemas.py` (+ `frontend/src/api.ts`). Highlight rules:
`citations/resolver.py`. Tests: `tests/integration/test_api.py`, `tests/security/test_api_security.py`,
`tests/integration/test_citation_resolver.py`, `frontend/src/ui.test.tsx`, `frontend/e2e/`.

## Plain language
The answer is only shown after it has been checked, the link to a source is a number the server
looks up (so it cannot be pointed at someone else's document), and the yellow box is drawn exactly
on the quoted words when we know where they are — otherwise we say it is approximate.
