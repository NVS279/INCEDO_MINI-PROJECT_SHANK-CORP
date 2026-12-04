# SHANK CORP — Company Bible (fictional, synthetic)

> Everything here is invented for an internship prototype. Numbers are **not** repeated here:
> they live in `facts.yaml` (rules) and the generated tables (records). This file explains the
> company so authors of documents and questions stay consistent. Cite fact keys, e.g. `travel.per_diem_domestic_inr`.

## Who we are
SHANK CORP (`shankcorp.example`) is a mid-size IT services and enterprise-software company founded
in 2009 (`company.*`). HQ is Hyderabad; offices in Bengaluru, Pune, Singapore and London
(`offices`). Fiscal year runs April–March (`company.fiscal_year`). 500 active employees.

## Organisation (8 departments, 5 grades)
| Dept key | Department | Head title | Headcount |
|---|---|---|---:|
| it | IT & Engineering | Head of IT & Engineering | 150 |
| operations | Operations & Services (includes the **Services Head**) | Head of Services & Operations | 120 |
| finance | Finance | Chief Financial Officer | 80 |
| sales | Sales & Marketing | Head of Sales & Marketing | 60 |
| hr | Human Resources | Chief Human Resources Officer | 40 |
| legal | Legal & Compliance | General Counsel | 25 |
| admin | Administration | Head of Administration | 20 |
| executive | Executive Leadership | Chief Executive Officer | 5 |

Grade split per department is in `facts.yaml → departments.*.grades` (spec table; the
non-Finance distribution is a **proposed deterministic design**, not company data).
Grades: L1 Associate, L2 Senior Associate, L3 Manager/Team Lead, L4 Senior Manager/Director,
L5 Department Head. **Grade is an attribute, never an authorisation by itself.**

Structure (generated): each department has a leadership team `TM-<DEPT>-LD` (head + L4s) and one
delivery team per L3 lead (`TM-<DEPT>-NN`). L1/L2 → their team lead → an L4 → the head → the CEO.
The CFO is the Finance head (not double-counted in Executive). Executive = CEO (L5) + 4 L4 staff.

## Rules that matter most (see facts keys)
Leave (`leave`, India; SIN/LON addenda in `leave_intl`), hybrid work (`work_from_home`), travel
and per-diem (`travel`), expenses and approval thresholds (`expenses`), procurement (`procurement`),
IT SLAs (`it_service`), security (`security`), responsible AI (`ai_usage`), retention (`retention`),
referral bonus (`referral_bonus_inr`), customer SLAs (`customer_support_sla`).
Currency: INR base; fixed FY2026-27 planning rates; convert per line, round half-up to 2 dp, then sum.
Dates: stored UTC; displayed Asia/Kolkata; a policy applies from 00:00 local on `effective_from`.

## Ownership and authority (summary — full model in `authority.yaml`)
Every document has one primary owning department (topic ≠ owner: a Finance travel policy may
mention HR). Joint documents (payroll policy HR+Finance; procurement Admin+Finance) need every
owner's approval. Only a department's own authorised staff can draft/publish for it; a domain
classifier only *suggests*. Admin roles do not imply content access.

## Policies
`policy_registry.yaml` lists 15 policies, 10 with superseded versions and one approved
future-effective version (referral v3, 2027-04-01).

## Corpus plan
`corpus_plan.csv` (generated from `corpus_plan_spec.yaml`) plans 180 logical items:
owner × source × format × access scope × phase. Documents themselves are created in P1/P3/P5.
