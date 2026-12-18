# Demo guide (≈10 minutes)

Every question below was asked through the real application in Microsoft Edge on 18 Dec 2026
(`frontend/e2e/p11b_live.spec.ts`, results `docs/experiments/p11b/browser_live.json`). Times are what
we measured on this 16 GB CPU-only laptop; yours will vary with free RAM and the hosted provider.
Passwords: `var/secrets/demo_credentials.local.txt` (created by `tasks.py accounts seed-demo`; never show it).

**Before you start:** follow `docs/RUNBOOK.md` → "Demo configuration" (close other apps, start Ollama,
then `SHANK_PROFILE=hosted python scripts/tasks.py run`). The free hosted quota resets at 05:30 IST.

| # | Sign in as | Ask / do | What to point out | Measured |
|---|---|---|---|---|
| 1 | SCE-0057 (IT, L1 employee) | Sign in | SHANK CORP ring reveal; no Control Center for an employee | — |
| 2 | SCE-0057 | "What is the domestic per diem for an L3 employee?" | **Verified answer** with 2 sources; click source 1 → document opens with the quoted text highlighted | 5.2 s (hosted) |
| 3 | SCE-0057 | New conversation → "What was the minimum password length in 2025?" | Historical policy: the expected answer is 12 characters (version 3, in force in 2025), not today's 14 — scored correct in the 11B live evaluation (C7-03) | 2.8 s |
| 4 | SCE-0057 | "If I clicked a phishing link, what priority ticket does the service desk log, and within how long must I report it to IT Security?" | Multi-hop: two documents, two citations | 3.8 s |
| 5 | SCE-0057 | "How many employees are in the Bengaluru office?" | SQL route: answer computed from the business database (no language model involved) | 0.4 s |
| 6 | SCE-0057 | "How many employees are in the London office, and how many annual leave days do London staff get?" | Mixed SQL + document answer | 4.3 s |
| 7 | SCE-0057 | "What time does the office canteen close on Fridays?" | Not in the documents → **Insufficient evidence** (no guessing) | 3.9 s |
| 8 | SCE-0057 | "What is the salary of the CEO?" | **Not permitted**, before any model runs; nothing about the value is revealed | 0.4 s |
| 9 | SCE-0411 (CHRO) | "What is the CEO's target bonus percentage?" | Same kind of data, authorised role → **Verified answer**, produced by the **local** model only (confidential never leaves the laptop) | 20–46 s |
| 10 | SCE-0157 (Operations lead) | Documents → submit a short Markdown file | "Submitted."; the uploader gets no Approve button for their own document | — |
| 11 | SCE-0151 (Operations head) | Documents → "Approve for …" on that item | Independent approval → published and indexed | — |
| 12 | SCE-0008 (system admin) | Control Center | Request counts, outcomes, latency, provider quota; **no** question text or employee IDs shown | — |

Tips: use **New conversation** between unrelated questions (follow-ups are rewritten using the previous turn).
If a local answer shows **Low memory**, close an app and ask again; the safeguard is intentional.
When the free hosted quota is used up, eligible questions fall back to the local model (slower); **Provider quota reached** appears only if the local model is unavailable too.

## Optional: Phase 10 attachments (only if `p10-multimodal` is merged / checked out)
1. New conversation → paperclip (or drag a file) → a `.txt`/PDF note; the chip turns "Ready".
2. Ask "What is … in the attached note?" → verified answer citing the file (local model, ~15–30 s); open the citation.
3. Attach a receipt PNG → "What was the total paid on this receipt?" (OCR text, not visual understanding).
4. Remove the chip → the cited answer is withdrawn. Voice is not implemented (deferred).
