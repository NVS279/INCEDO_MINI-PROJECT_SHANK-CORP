# SHANK CORP Knowledge Assistant

An enterprise GenAI knowledge assistant for a **fictional** company (SHANK CORP, `shankcorp.example`),
built as an internship prototype. Employees ask questions in plain English and get answers grounded
in the company's policies, records and databases, with **verified, clickable citations**. Every answer
respects who the employee is and what they are allowed to see. It runs on a 16 GB Windows laptop,
CPU only, at zero cost: local models by default, plus opt-in free hosted models for non-sensitive data.

All company data is synthetic. No real person, customer or company is described.

## The business problem and the solution
| Problem in a real company | What this assistant does |
|---|---|
| Policies are spread over PDFs, scans, spreadsheets and wikis, with old and new versions | Ingests PDF/DOCX/XLSX/CSV/HTML/Markdown and scanned images (OCR), tracks versions and effective dates, answers "what was the rule in 2025?" |
| Employees cannot tell whether an AI answer is true | Answers only with claims whose quotes are found word-for-word in an authorised source; the server builds the citation link; unsupported claims are dropped; otherwise it refuses |
| Confidential HR/finance data must not leak | Deny-by-default access control inside retrieval and SQL; department scopes; a who-may-learn-what rule set for pay, ratings, discipline; confidential data never leaves the machine |
| Some questions need numbers from databases, not documents | A guarded NL→SQL route over the business database, and mixed SQL + document answers |
| Uploaded documents can be wrong or malicious | Department-owned upload, independent approval before publication, prompt-injection and secret scanning, quarantine |
| Operators need to see whether it works | Control Center (masked metrics, latency, outcomes, quota), audit log, evaluation harness with frozen datasets |

## Supported use cases (all verified in the final phase, see `docs/phases/phase-11b-report.md`)
- Company policy questions (travel, expenses, leave, IT security, procurement, HSE, …)
- Historical-policy questions ("What was the per diem on 1 June 2025?", "How did version 3 differ from version 4?")
- Multi-hop questions across documents, and SQL / mixed SQL + document questions
- "About me" and directory questions (my manager, my grade, who heads Finance)
- Confidential answers for authorised roles (processed only by the local model), denial for others
- Document upload → independent approval → publication; Control Center for admins/auditors

## Architecture in one picture
```mermaid
flowchart LR
  U[Browser: React UI] -->|session cookie, loopback| API[FastAPI]
  API --> AUTH[Sign-in, roles, departments]
  API --> SVC[Answer service]
  SVC --> R{Router: policy / SQL / mixed / directory / sensitive-topic rule}
  R -->|SQL| SQL[Template NL→SQL, ACL in SQL] --> BDB[(business.sqlite)]
  R -->|documents| HY[Hybrid retrieval: BGE-small dense + BM25, ACL + effective date inside both]
  HY --> RR[bge-reranker-v2-m3 INT8] --> CTX[Context: version notes, table trim]
  CTX --> EG{Egress policy by data class}
  EG -->|public/internal, opt-in| HOST[Groq → Gemini free tier]
  EG -->|confidential/restricted/unknown| LOC[Ollama qwen2.5:3b local]
  HOST & LOC --> VER[Verification: quotes, numbers, units, entities, local NLI] --> CIT[Server-built citations] --> API
  ING[Upload / ingest: parse + OCR, scan, chunk, approve, index] --> HY
  API --> OPS[Control Center + audit]
```
Details: `docs/ARCHITECTURE.md` (flows, data model), `docs/PROJECT_STRUCTURE.md` (code map),
`docs/adr/` (one record per decision, 0001–0029).

## Technology choices (and why)
| Part | Choice | Why (measured, see `docs/EXPERIMENTS.md`) |
|---|---|---|
| Parsing/OCR | pypdf/python-docx/openpyxl + Tesseract 5.5 | Free, offline, CPU; OCR confidence feeds a low-confidence-number guard |
| Chunking | Table-aware recursive, 300/380 tokens, 30 overlap | Best evidence recall in the P2 bake-off; tables kept as "Header: value" rows |
| Embeddings | BAAI/bge-small-en-v1.5 (+ contextual prefix) | Recall close to larger models at a fraction of RAM/latency on CPU |
| Retrieval | Hybrid dense (embedded Qdrant) + BM25 (SQLite FTS5), weighted 0.5 | Hybrid beat either alone on exact terms (IDs, grades) and paraphrases |
| Reranker | bge-reranker-v2-m3 INT8, pool 5 | Largest MRR gain; INT8 keeps it under 1 s |
| Answer models | Local `qwen2.5:3b-instruct` (Ollama); hosted Groq `openai/gpt-oss-20b` → Gemini `gemini-3.1-flash-lite` | 3B fits the RAM budget; hosted is free-tier, opt-in, non-sensitive data only |
| Verification | Deterministic quote/number/unit/entity checks + DeBERTa-v3-xsmall NLI (ONNX) | Security and grounding decisions are code, not prompts |
| App | FastAPI + SQLite (Alembic) + React/Vite | Single process, local, testable |

## Security in brief
Deny by default. Authentication (Argon2 passwords, sessions, lockout); roles and department scopes;
access filters inside dense search, BM25 SQL and business SQL; citations, downloads and history are
re-authorised; a sensitive-topic rule set decides who may learn pay/ratings/discipline/personal data;
confidential/restricted/unknown data never leaves the machine (egress policy + allowlist); input,
upload and output guards (prompt injection, secrets, PII); atomic hosted-quota reservation; RAM-based
admission so only one heavy model runs at a time. Admin rights do not grant business content access.
See `docs/THREAT_MODEL.md`, `docs/DATA_GOVERNANCE.md`, `docs/RESPONSIBLE_AI.md`.

## Results
Final measured results, targets and unmet requirements: **`docs/FINAL_EVALUATION.md`**.
Method and dataset splits: `docs/EVALUATION.md`. Honest summary: 0 observed access or egress leaks;
grounding (quotes verified) above target; answer correctness, citation accuracy and refusal rate
below their targets; local CPU answers are slow (tens of seconds).

## Install and run (Windows, no admin rights)
Requirements: Windows 10/11, Python 3.12 or 3.13, Git, 16 GB RAM (≈7 GB free), Tesseract 5.5 and Ollama
installed; Microsoft Edge for the UI tests. Hosted models are optional (free API keys in `.env`).
```
python scripts/tasks.py setup            # project-local uv + .venv from uv.lock
python scripts/tasks.py fetch-models --nli       # embedder + OCR + NLI models (one-time)
python scripts/tasks.py fetch-models --rerankers  # reranker (~590 MB, one-time)
ollama pull qwen2.5:3b-instruct          # one-time local answer model (~1.9 GB)
python scripts/tasks.py seed             # synthetic company master data
python scripts/tasks.py corpus           # synthetic document corpus
python scripts/tasks.py business-db      # business database for SQL questions
python scripts/tasks.py ingest           # parse, OCR, chunk, embed, index (~minutes)
python scripts/tasks.py accounts seed-demo   # demo passwords -> var/secrets/demo_credentials.local.txt
python scripts/tasks.py ui-build         # build the React UI
python scripts/tasks.py check            # lint + mypy --strict + tests + coverage
```
Start (see `docs/RUNBOOK.md` → "Demo configuration" for the RAM-safe order):
```
OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_NUM_PARALLEL=1 OLLAMA_HOST=127.0.0.1:11434 ollama serve   # Git Bash, own window
python scripts/tasks.py run              # offline; or: SHANK_PROFILE=hosted python scripts/tasks.py run
```
Open http://127.0.0.1:8000 and sign in with a demo account. Demo script: **`docs/DEMO_GUIDE.md`**.
Hosted (optional): copy `.env.example` to `.env` and add free keys (`GROQ_API_KEY`, `GEMINI_API_KEY`);
never enable billing on those accounts. Without keys everything runs locally.

## Documentation map
`docs/RUNBOOK.md` (operations, troubleshooting) · `docs/DEMO_GUIDE.md` · `docs/FINAL_EVALUATION.md` ·
`docs/FEATURES.md` (feature → code → test) · `docs/ARCHITECTURE.md` · `docs/MODEL_REGISTRY.md` ·
`docs/EVALUATION.md` · `docs/EXPERIMENTS.md` · `docs/BACKLOG.md` (known limitations) ·
`docs/phases/` (one report per phase) · `docs/LEARNING_NOTES.md` · `docs/PROJECT_STATE.md`.
