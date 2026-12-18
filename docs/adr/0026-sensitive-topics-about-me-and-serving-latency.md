# ADR 0026: Sensitive-topic guard, "about me" answers and serving latency (Phase 7C)

Status: accepted by the user in chat on 2026-12-18 (plan approved: "yes the plan looks good";
reporting-line model confirmed: "yes thts what im talking abt"). Phase 7 final approval is
still pending Phase 7B.

## Context
The user's live test of the pre-7A server on 2026-12-18 found these problems:
- **"Nearest fact" answers.** An IT L1 asking the CEO's salary got a contract approval limit, and
  "what department do I work in?" got a random leave-report row. Both were labelled "Verified".
  Neither was an access leak: every cited document was employee-wide. But the answers were
  wrong, looked like leaks and gave no role-aware explanation.
- **No "about me" support.**
- **53–115 s per answer.**

The role-test baseline (`data/eval/roles_p7c.yaml`, model-free nearest-fact stand-in) passed
**11/30**.

## Decision
1. **The user's rule** (2026-12-18):
   - **Visible to every employee:** directory facts (name, title, grade, department, office) and
     published policies (including grade-based entitlements).
   - **Visible only through the reporting line or a job role:** pay, perks received, ratings,
     disciplinary records, a person's leave, personal details and executive material. The
     qualifying roles are:
     - yourself;
     - the subject's team lead or department head;
     - HR or Finance leadership;
     - a named grant.
   - **Never authority on its own:** grade (spec 01-B) and admin roles.
2. **`guardrails/sensitive.py` + `data/sensitive_topics.yaml`.** Deterministic; no prompts.
   - **Before retrieval:** detect the topic and the subject (a named employee, a role word such as
     CEO or CXO, a department or grade group, "my team", or yourself). If the subject is someone
     else and the asker lacks the scope, refuse with a topic message.
   - **The message depends only on the topic and the role**, never on whether a document exists,
     so a refusal reveals nothing about what is stored.
   - **After verification:** a sensitive answer must cite a line containing the asked attribute
     and the person (and executive-owned sources for executive material). Otherwise it is refused.
   - **The guard only narrows access.** The document ACL and SQL row scope still apply.
3. **"About me"** (`generation/profile_answer.py`):
   - Own department, team, grade, title, manager, office and ID come from the server-side identity,
     with no model, status `info` and the label "From your employee profile".
   - "Who is the head of X / who is the CEO?" is answered from the directory.
   - "My per diem / my leave" style policy questions get the asker's grade and office appended,
     and the answer says so.
   - Pay is never treated as a profile field: "my salary" uses the self-service SQL scope.
4. **Quote matching** (`generation/verification.py`):
   - **Letter case is ignored.** The live model wrote "Monthly Fee" for "Monthly fee" and a correct
     answer was refused.
   - **Scanned sources only:** isolated OCR glyphs (`: | ~ _ '` and a period that is not a decimal
     point) are ignored.
   - **Still exact:** words and digits, in order. The citation still shows the source's own text.
5. **Serving latency:**
   - The API keeps the local model loaded (`generation.serve_keep_alive: "10m"`), so Ollama
     reuses the cached instruction prefix.
   - Admission still applies: before reranking, the model is unloaded if free RAM would fall below
     reranker estimate + 2 GB reserve.
   - The UI shows the titles of the authorized documents being read (`on_sources`; titles only,
     never text).
   - Hybrid (hosted) serving is the fast path for public and internal content. Confidential and
     restricted content stays local.

## Measured (2026-12-18, this laptop)
| Item | Before | After |
|---|---|---|
| Role test (31 cases, model-free) | 11/30 (no access leaks; 19 failures were nearest facts, missing "about me", and 2 test errata) | **31/31** |
| Version fixtures (replay of saved 7A outputs) | 12/15 | **14/15**: the one left is a fabricated quote, correctly rejected |
| Other replays (calibration 40, local_v3, multi-hop, 3 hosted screens) | — | unchanged, no regression |
| Local answer, cold (model unloaded every time) | 43–74 s | — |
| Local answer, warm (`keep_alive` 10m) | — | **32–35 s** (prompt 17–19 s, generation 8–9 s, retrieval 1–2 s); free RAM 3.8 GB |
| Hosted (Groq/Gemini), warm | — | **3.9–5.3 s** (9.6 s on the first question: search models loading) |

## Consequences and limits
- **Local generation is CPU-bound.** About 40 prompt tokens/s and 9 output tokens/s. Confidential
  answers therefore take about 30 s on this laptop: well short of 5–7 s, but by design, because
  confidential data never leaves the machine. A GPU server would take about 2–3 s.
- **Hosted answers depend on free quotas.** Groq allows about 100 requests a day (rolling) and the
  app caps Gemini at 50 a day. When a quota is exhausted the router falls back to local, which is
  slow but still correct.
- **Topic detection is pattern-based.** A sensitive question phrased in an unforeseen way passes
  the pre-check, but it is still bounded by the document ACL, the SQL scope and the
  post-verification attribute check. New phrasings are added in the YAML.
- **The general relevance threshold (0.2, ADR 0017) is unchanged** for non-sensitive questions.
  A nearest-fact answer to an ordinary question can still pass if it shares key terms.
- **The warm model is an interpretation of CLAUDE.md rule 3** ("no local LLM overlap with
  reranking"):
  - The LLM and the reranker never run at the same time (the heavy-model lock serializes them).
  - They share RAM only while the measured headroom allows; otherwise the LLM is unloaded first.
  - To return to strict unload-after-each-answer, set `generation.serve_keep_alive: "0"`.

## Alternatives rejected
- **Grade-based access** ("L5 sees L4 data"). It contradicts spec 01-B, and in practice an L5 in IT
  would see Finance staff pay.
- **Distinct "exists but restricted" messages.** They leak that a document exists.
- **LLM-based topic classification.** Security decisions must be deterministic code, and it would
  add model latency.
- **qwen3:4b or a smaller local model for speed.** 4B is slower (ADR 0024 addendum); a model
  below 3B loses quality.
