# Deployment decision
Status: **deferred by user (2026-12-04)** — build the full local application first, keep it cloud-compatible, decide after the core is complete. Reviewer URL requirement not yet confirmed.

Question for the reviewer/company: *Is a public URL required, or is a local reviewer demo
(fresh clone + one-command run on Windows) acceptable?*

Current plan regardless of answer: local-first delivery is core (ADR 0001). No cloud resources
created; no ports exposed; no tunnels. If a URL becomes mandatory, Phase 11 evaluates free hosting
against measured peak RAM and terms; if infeasible, report a blocked requirement and seek an
approved alternative.
