# ADR 0022 — Real sign-in, server-side sessions and department document governance (Phase 6)

Status: accepted (Phase 6, 2026-12-17; conditional user-authorised run, not external review)

## Context
Phase 4 used local "dev personas": anyone at the keyboard could pick an employee. Phase 5 added
SQL and table citations behind that stand-in. The spec (01-B/C, 02-D/E, 05-A) requires real
authentication, department-scoped upload/review/publish, no admin bypass, and deny-by-default
across every surface, without paid services and on a 16 GB CPU-only laptop.

## Decision
1. **Passwords:** Argon2id (`argon2-cffi`; m=64 MiB, t=3, p=1, RFC 9106-style, laptop-sized).
   Only hashes are stored. Rehash on parameter change. Unknown IDs are verified against a dummy
   hash (equal timing) and get the same generic error. Minimum length 12, no employee ID inside.
2. **Sessions:** opaque 256-bit tokens in an httpOnly, SameSite=Strict, Path=/api cookie (Secure
   is required by start-up for any non-loopback bind). The DB stores SHA-256(token) only.
   Idle 30 min (sliding), absolute 8 h, logout, logout-everywhere, admin revocation, account
   disable, and directory deactivation all end a session. Login always issues a new token (no
   fixation). Identity is re-resolved from the directory on every request.
   Rejected: JWT. It cannot be revoked without a server-side list anyway, and it adds key management.
3. **Throttling:** 5 failures per account and 20 per address within 15 min lock that key for
   15 min (HTTP 429). Keys are hashed at rest.
4. **CSRF:** the existing custom header (`X-Shank-Client: web`) plus the Origin check on every
   state-changing request, together with SameSite=Strict. A custom header cannot be sent
   cross-site without a CORS preflight, and the API's CORS allowlist refuses that preflight.
5. **Dev personas:** off by default (`api.dev_identities: false`). The routes return 404. The
   persona mode stays available for automated tests only and still refuses non-loopback binds.
6. **Admin separation:**
   - `system_admin` can revoke sessions and disable/enable accounts;
   - `security_auditor` reads audit METADATA (id, time, actor, action, outcome, target; never
     detail or text);
   - neither role grants upload, approval or document read. Their own department grade still
     applies (the system admin is an IT L3 and may upload IT documents like any IT L3).
7. **Governance** (`ingestion/governance.py`):
   - **Upload:** the uploader's department must equal the declared owner, which must equal the
     `authority.yaml` taxonomy owner for the document type. This is checked before any byte is
     stored. Co-owners come from the taxonomy; the ACL comes from a fixed per-owner preset.
     Public access is allowed only for `public_ok` types.
   - **Quarantine:**
     - sensitive content under a public/internal label is quarantined (`sensitivity_mismatch`);
     - a confident advisory classifier mismatch is quarantined (`domain_mismatch:<dept>`). The
       detected department's reviewer sees minimal metadata only (no text) and may release or
       block the document.
   - **Approval:** the approver is never the uploader. It must be the head or an unexpired
     delegated reviewer of every required scope (joint HR+Finance needs both). Publishing
     happens only when all scopes have approved.
   - **Retire / revoke:** retirement and ACL narrowing are effective at once (retrieval
     re-authorizes every hit against the catalog), then the index is rebuilt. Widening access
     requires a new reviewed version.
   - **Versions:** replacement requires the same owner and type and a later effective date; on
     publish the old version gets `effective_to` and `superseded`.
8. **Index consistency:** publish, retire and revoke rebuild a new index revision atomically,
   inside the API's answer lock (no answer runs while the embedded store is swapped). Vectors
   are reused only when a stored embedding key (sha256 of embedder id + exact embedded text)
   matches, so only new chunks are embedded. The key is not part of the revision hash.

## Advisory classifier
- Deterministic keyword vocabulary aligned to the `authority.yaml` taxonomy (`data/domain_vocabulary.yaml`).
- Measured on published documents:
  - tuned only on odd-numbered documents (benign false-mismatch rate 5/78 = 6.4%);
  - reported once on even-numbered documents: **6/80 = 7.5%** (each false mismatch costs one
    cross-department review, never a leak or a publish).
- Synthetic disguised Services→Finance uploads are detected in tests. Human approval is always
  required and is independent of the score.

## Consequences
- The first publish after this change re-embeds the whole index once, because older vectors
  carry no key (measured in the Phase 6 report).
- Sessions are server-side, so a DB copy cannot be replayed as cookies.
- Limitations:
  - no MFA and no self-service password reset (admin CLI `tasks.py accounts set-password`);
  - throttling by address is coarse behind NAT (local app);
  - quarantine review UI is minimal.
