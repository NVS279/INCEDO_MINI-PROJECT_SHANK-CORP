# Requirements traceability (problem statement / business need → feature → code → test → phase → evidence)
Status: ✅ done with evidence · 🟡 design/contract only · ⏳ planned

| ID | Requirement | Feature / module | Test | Phase | Status / evidence |
|---|---|---|---|---|---|
| R01 | Structured + unstructured ingestion | `ingestion/` parsers; master data generator (`structured/`) | `tests/unit/test_master_data.py`, `tests/integration/test_corpus_and_ingestion.py` | P0 data, P1–P5 parsers | 🟡 P1: 20 items, 8 formats incl. 2 OCR scans, all published |
| R02 | Embedding repository | Qdrant embedded (`indexing/`) | `tests/integration/test_storage.py`, integration tests | P0 probe, P1–P3 | ✅ P1: BGE-small + revisioned Qdrant, 137 chunks |
| R03 | RAG with citations | retrieval/generation/verification | `test_answer_security.py`, exp_001 | P1, P4, P7 | 🟡 P1 CLI baseline (see exp_001) |
| R04 | API + lightweight UI | FastAPI, React | — | P1, P4, P11 | ⏳ |
| R05 | Citation grounding (exact quote, clickable) | verifier + source viewer | `test_answer_security.py` | P1/P4 | 🟡 exact quote + doc span verified (P1); clickable viewer P4 |
| R06 | Prompt optimisation | prompt variants + experiments | — | P7 | ⏳ |
| R07 | Automated evaluation | eval harness, golden set | `data/eval/seed_questions_p1.yaml`, `evaluation/` | P1/P5/P7 | 🟡 exp_001 dev baseline (44 cases) |
| R08 | Guardrails | egress policy ✅; input/output guards ⏳ | `tests/security/test_egress_policy.py` | P0, P6, P8 | 🟡 egress ✅ |
| R09 | Observability | request IDs ✅, traces ⏳ | `tests/unit/test_core_basics.py` | P0, P9 | 🟡 |
| R10 | Access control (RBAC/ABAC/ACL, deny by default) | `data/authority.yaml`, roles | `test_access_and_authority.py`, ACL eval cases | P0 design, P1, P6 | ✅ P1 core enforcement (filter + re-auth); login P6 |
| R11 | Department-scoped publishing; classifier advisory | `auth/authority.py`, `ingestion/pipeline.py` | `test_ingestion_security.py` | P1, P6 | 🟡 owner-scope + approval enforced for scripted import; classifier P6 |
| R12 | Zero cost, offline default | config gate + egress | `tests/unit/test_config.py` | P0 | ✅ hosted blocked by validator |
| R13 | 16 GB CPU-only, one heavy model | `core/resources.py` | `tests/unit/test_resources.py` | P0, P1, P9 | ✅ lock; reserve provisional |
| R14 | Versioned/conflicting policies | facts versions, registry, traps | `test_as_of_and_versions.py` (S09) | P0, P1, P3, P5 | 🟡 deterministic as-of version selection (P1) |
| R15 | Safe text-to-SQL | structured/ | — | P5 | ⏳ |
| R16 | Provider fallback / offline operation | `generation/llm_client.py` gateway | `tests/unit/test_llm_gateway.py` | P0 contract, P6/P9 | 🟡 contract ✅ |
| R17 | Reproducible Windows setup | `scripts/tasks.py`, `uv.lock` | `tasks.py check` | P0 | ✅ |
| R18 | Public URL (if reviewer requires) | `DEPLOYMENT_DECISION.md` | — | P11 | ❓ pending user answer |

## Business scenarios (from master prompt §1) mapped to first evidence phase
Find policy fast → P1/P3 · Wrong answers → P1/P7 · Trust citation → P4 · Outdated/conflicting → P3/P5 ·
Sensitive exposure → P1/P6 · Unauthorised publication → P6 · Malicious input → P8 · SQL → P5 ·
Complex questions → P3 · Provider failure → P6/P9 · Missing knowledge → P1/P9 · UX/maintenance → P4/P9/P11.
