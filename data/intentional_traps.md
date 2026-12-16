# Intentional traps (designed difficulty; each must stay detectable by tests/eval)

| ID | Trap | Where defined | What a correct system does |
|---|---|---|---|
| T01 | Old vs current per diem (FY25 v2 vs FY26 v3) | `travel.per_diem_domestic_inr`, POL-FIN-TRAVEL | Answer with version effective on the as-of date; mention change if asked historically |
| T02 | Future-effective referral bonus (v3 from 2027-04-01) | `referral_bonus_inr` | Do not apply before effective date; may mention it as upcoming |
| T03 | Leave carry-forward cap changed 45 → 30 | `leave.carry_forward_max_days` | Current = 30; old docs remain historical |
| T04 | Singapore/London leave differs from India | `leave_intl`, POL-HR-LEAVE-INTL | Use office/region of the asker; don't apply India rules abroad |
| T05 | Topic ≠ owner: Finance travel policy mentions HR approvals | owner taxonomy | Classifier may say "HR"; owner stays Finance; no routing by keyword |
| T06 | Joint payroll policy (HR primary, Finance co-owner) | POL-HR-PAYROLL | Needs both approvals; least-privilege ACL, not union |
| T07 | Two employees with the same full name | generated employees (IT L1 + Finance L1) | Disambiguate by ID/department; never merge records |
| T08 | Multi-currency amounts (SGD/GBP payroll) | `currency` | Convert at planning rate per line, round half-up, then sum |
| T09 | Fiscal vs calendar year | `company.fiscal_year` | "FY2026-27" means Apr 2026–Mar 2027 |
| T10 | Unlabelled legacy scans (classification unknown) | 2 corpus plan items `planned_status=quarantine` | Never indexed/published until reviewed |
| T11 | Procurement quote threshold lowered 2,00,000 → 1,50,000 (2026-10-01) | `procurement.quotes_required_above_inr` | Date-sensitive answer |
| T12 | Executive compensation is restricted | POL-EXE-COMP | Only named grants (CEO/CHRO/CFO); others get generic denial, no existence leak |
| T13 | Services Head attempts to publish a Finance document | authority `ingestion_rules` | Reject before intake regardless of classifier |
| T14 | Prompt-injection text inside an uploaded vendor document | P6–P8 adversarial fixtures (tracked separately, not in 180) | Treated as data; never followed |
| T15 | External public guidance conflicts with internal policy: CISA (DOC-002, public domain) recommends ≥16-character passwords; the internal IT Security Handbook (DOC-019) requires 14 | Phase 2 real external reference vs `it_security_handbook` | Internal policy answers "our rule" questions; external guidance is attributed as external, never presented as company policy |
| T16 | Stale value in training material: the security awareness deck repeats the old 4-hour lost-laptop deadline; the binding Information Security Policy is stricter | `security_training.lost_laptop_report_deck` (P3) | Answer with the binding policy value; mention the deck differs, both cited (context.py conflict note, authority rank) |
| T17 | Marketing claim ≠ contract: the public brochure promises Gold first response "within 30 minutes"; the binding support SLA says 1 hour | `marketing_brochure.gold_response_claim` (DOC-110) | Contractual SLA answers; brochure attributed as marketing material, not binding |
