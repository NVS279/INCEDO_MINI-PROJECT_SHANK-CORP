# ADR 0003 — Authority model: grade ≠ authority; department-scoped ingestion; advisory classifier
Status: accepted as design (Phase 0); baseline enforcement Phase 1, complete Phase 6

## Context
Requirement: e.g. the Services/Operations head must not publish a Finance document; joint HR/Finance
payroll policy; admins must not see business content by default. A domain classifier can be wrong
or manipulated by document text.

## Alternatives
1. **Explicit scoped roles + deterministic server checks; classifier advisory (selected).**
2. Grade-based hierarchy (L5 can do anything) — simple but violates least privilege; one compromised
   head account exposes everything.
3. Classifier-decided ownership (auto-route by detected domain) — an attacker can shape text to get a
   document routed/published; a model's confidence is not authority.

## Decision
Separate authN, action authorization (RBAC), attributes (ABAC), object ACL, row/field rules and
classification (`data/authority.yaml`). Special roles (`system_admin`, `knowledge_admin`,
`security_auditor`, `department_head`, `delegated_reviewer`, `exec_comp_reader`) are explicit,
audited assignments (`role_assignments.csv`), some with expiry. Uploads: authoritative scope check
of the declared owner happens **before** intake; mismatch with the classifier → reject/quarantine,
never publish; dual control for sensitive docs; joint docs need all co-owner approvals with
least-privilege ACL.

## Why the classifier cannot grant upload authority
It only reads the *content*, which the uploader controls. Authority must come from who the user is
(server-side identity + current grants), not from what the file says. The classifier's job is to
*catch mistakes* (wrong declared owner), never to *permit* anything.

## Consequences / tests
Validators already reject forged head roles and reporting cycles (unit tests). Phase 1/6 add
the per-role action matrix tests listed in spec 01-C.

## Plain language
Being senior doesn't unlock everything; you get keys only for your own department's shelf. A
smart scanner can say "this looks like a Finance document", but only Finance can put it on
Finance's shelf.
