# ADR 0029 — Phase 11A: dark design system, lazily loaded 3D brand reveal, text-only answer layout

**Status:** accepted (Phase 11A, 2026-12-18) · **Related:** ADR 0022 (sign-in), 0024 (verified-only answers), 0028 (Control Center)

## Context
The Phase 4–9 React UI worked but looked like a default template (light slate palette, header buttons, no brand).
Phase 11A asked for a premium dark identity, a signature SHANK CORP 3D reveal, a redesigned home, composer,
conversation, citation and governance views, within a 60-minute timebox, with no backend, security or evaluation changes.

## Decisions
1. **Tokens in Tailwind 4 `@theme`** (`frontend/src/index.css`): ink `#09090B`, three surface levels, line colours,
   off-white / muted / subtle text, titanium accent, one restrained cyan accent, semantic ok/warn/bad, violet only for
   structured-data citations. A handful of `@layer components` primitives (`.btn`, `.field`, `.panel`, `.chip`,
   `.eyebrow`, `.wordmark`); everything else stays utilities. Local system fonts (Segoe UI Variable / system-ui); no CDN.
2. **Brand reveal = real text + a temporary WebGL overlay** (`components/BrandReveal.tsx`). The wordmark is HTML text;
   the O of CORP is laid out at opacity 0 so the width never changes. `three` is **dynamically imported** (own chunks,
   ≈190 kB gzip, not in the main bundle). The ring's target is the O's *ink box* measured every frame
   (`measureText` bounding box + a zero-size baseline probe), so alignment holds across viewports and resizes.
   Timeline ≈2.2 s: cubic drop with X/Y tumble → damped bounce + 3 px CSS shake → point-light sweep → canvas
   fades while the typographic O fades in → renderer, geometries, textures, PMREM env disposed and the canvas removed.
   Material: `MeshPhysicalMaterial` metalness 0.95, roughness 0.2, procedural brushed roughness/bump map, clearcoat,
   `RoomEnvironment` reflections, cool-white rim + low cyan point light. Plays on mount and when `playKey` changes
   (only *New conversation* bumps it); history, re-renders and the conversation view never replay it.
   Reduced motion, no `WebGL2RenderingContext`, or any load error → static wordmark immediately.
3. **No GSAP / React Three Fiber.** One timeline of ~60 lines of `requestAnimationFrame` code was smaller than adding
   two dependencies; R3F would also keep a React reconciler around for a 2-second effect.
4. **Answer layout stays text-only.** `AnswerText` gained a line-based layout pass (headings, bullet/numbered lists,
   pipe tables) that produces React elements whose content is still text nodes; no Markdown/HTML parser, no links,
   so the P4 "model output can never render HTML or links" guarantee is unchanged (tested).
5. **Outcome labels from `why.reason`** (insufficient evidence, not permitted, blocked by safeguards, could not verify,
   provider quota reached, low memory, search unavailable, timed out). Labels describe the *kind* of outcome only.
6. **Composer has no media buttons**; an `extraActions` slot is where Phase 10 controls will go.

## Alternatives rejected
- Pre-rendered video/GIF of the ring: cannot align to the live O across fonts/viewports; heavier; not reduced-motion aware.
- CSS-only 3D ring: no believable metal reflections.
- Keeping the ring canvas mounted: continuous GPU use and memory for no benefit.

## Consequences
- Main JS bundle ≈ 86 kB gzip; three.js only loads on the welcome screen when motion is allowed.
- Frontend role visibility (Control Center link) remains a display hint; the server still enforces every role.
- The reveal depends on the browser's font metrics; on systems without Segoe UI the system fallback font is measured
  instead, which still aligns because the O is measured at runtime.
