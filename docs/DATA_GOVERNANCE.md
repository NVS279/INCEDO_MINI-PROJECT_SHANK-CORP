# Data governance
All data is **synthetic** (fictional company, `shankcorp.example`); still handled as if real.

## Classification (independent of ACL)
public · internal · confidential · restricted · unknown (strongest). Derived data inherits the
strongest input. Mapping of planned access scopes: public→public, employee-wide→internal,
department/team→confidential, named/sensitive→restricted; 2 legacy scans planned as unknown
(quarantine). Planned mix (180 items): 27 public / 99 internal / 34 confidential / 18 restricted /
2 unknown.

## Egress (see ADR 0004)
Confidential, restricted and unknown never leave the machine; internal only with explicit item
approval + config; public only after PII/secret scan and the Phase 6 gate. Offline denies all.

Phase 6 (ADR 0023): enforced by `EgressPolicy` + `payload_scan` + `GuardedTransport`. Hosted is
opt-in (`SHANK_PROFILE=hosted`); free allowlisted models only; quotas persisted per provider;
SQL results, conversation history and verification never leave. Gemini free tier may use inputs
for product improvement, which is why only synthetic public/internal evidence is eligible.

## Document lifecycle (Phase 6, ADR 0022)
upload (owner dept = uploader dept = taxonomy owner) -> in_review -> approved by every required
scope (never the uploader; admins never) -> published -> retired / superseded. Quarantine for
sensitivity or domain mismatch; the other department sees metadata only. Narrowing access and
retiring are immediate (every read re-checks the catalog); widening needs a new reviewed version.
Previously shown answers built on a revoked source are hidden in history; content a user already
saw or copied cannot be recalled.

## Ownership
Primary owner per document type (`data/authority.yaml → owner_taxonomy`), co-owners for joint
documents, external references have an internal custodian and keep publisher/licence/date.

## Proposed non-Finance grade counts (design, not company data)
IT 95/30/18/6/1 · Ops 76/24/14/5/1 · Sales 38/12/6/3/1 · HR 25/8/4/2/1 · Legal 15/5/3/1/1 ·
Admin 12/4/2/1/1 · Executive 0/0/0/4/1 (L1..L5). Finance 50/15/10/4/1.

## Retention (business rules in `facts.yaml → retention`)
Payroll/expense 8 y; HR files 7 y after exit; contracts 8 y after expiry; audit 1 y; assistant
chat 90 d (v2, was 180 d); upload quarantine 7 d. App-level enforcement arrives in P6/P9.

## Sources & licences
Generated content: project-owned synthetic. External references (20 planned): only properly
licensed public documents with recorded publisher/licence/date; shortfall is recorded, never faked.
**Shortfall SF-EXT-P1:** the 4 Phase 1 external items (DOC-001, 003, 069, 161) are synthetic stand-ins
labelled "Synthetic stand-in for an external public reference" with `authority=external_reference`;
real licensed public references need user approval to fetch (open question at the Phase 1 gate).

**Phase 5:** 8 more U.S.-government public-domain references (NIST ×4, DOL ×2, FTC ×2; 17 U.S.C. 105),
URL, retrieval date, licence and sha256 in `data/external_sources.yaml`; ~2.8 MB downloaded, well under the
25 MB/document and 250 MB/phase authorization. cisa.gov and fcc.gov refused automated access (403) and two FTC
URLs returned 404: replaced by other public-domain pages, no workaround attempted.

## Structured business data (P5)
Canonical synthetic tables (`structured/business_data.py`) → `var/business.sqlite` with snapshot `BIZ-<hash>`.
Classification per dataset; row/field access in `auth/data_access.py` (named expiring grants, owning/department
heads, team managers, self service). Restricted fields (exception codes, asset cost, individual pay) need their own
grant; payroll summaries suppress groups < 5. SQL answers are never sent off the machine (offline profile).

## Security fixtures
Adversarial files live in `data/fixtures/security/` (e.g. wrong-owner Finance budget with an embedded
instruction), never in `data/raw/` or the manifest; tests generate malicious files on the fly in temp dirs.

## Audit
Ingestion and answers are audited in a SHA-256 hash chain (`core/audit.py`). Questions are stored only
as a hash prefix + length; answer text is not logged. Experiment summaries contain no answer text.
Python dependency licences: `docs/generated/python_licenses.md` (no GPL/AGPL found in Phase 0).

## Personal data
No real personal data. Synthetic employees have no real IDs (no Aadhaar/PAN/phone). Per-employee
CTC is restricted. Demo credentials will be created by a local seed script (P6), never committed.
