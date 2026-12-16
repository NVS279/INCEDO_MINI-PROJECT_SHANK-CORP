"""Deterministic generation of the SHANK CORP master data and the 180-item corpus plan.

Inputs (all in data/): facts.yaml (business rules + headcount), authority.yaml (owner taxonomy),
policy_registry.yaml (policies + versions), corpus_plan_spec.yaml (corpus matrices).
Same inputs + same seed => byte-identical outputs (verified by tests and output hashes).

Design notes
* Org structure: each department has a leadership team (head + L4s) and delivery teams, one
  per L3 team lead. L1/L2 report to their team lead, L3 -> an L4, L4 -> head, head -> CEO.
  So every reporting chain is same-department up to the head and ends at the CEO: no cycles.
* Grade never implies authority: special roles are separate, explicit assignments.
* One intentional duplicate full name (different people, different IDs) tests disambiguation.
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import yaml

from shank_assistant.structured.schemas import CorpusPlanItem, Employee, RoleAssignment, Team

DATA_DIR = Path(__file__).resolve().parents[3] / "data"
GRADES_DESC = ("L5", "L4", "L3", "L2", "L1")
DEPT_CODE = {
    "it": "IT",
    "operations": "OPS",
    "finance": "FIN",
    "sales": "SAL",
    "hr": "HR",
    "legal": "LEG",
    "admin": "ADM",
    "executive": "EXE",
}
JOIN_RANGE = {
    "L1": (2019, 2026),
    "L2": (2016, 2024),
    "L3": (2012, 2022),
    "L4": (2010, 2020),
    "L5": (2009, 2018),
}

# Synthetic name pools (common given/family names; combinations are fictional people).
FIRST_NAMES = [
    "Aarav",
    "Aditi",
    "Akash",
    "Ananya",
    "Arjun",
    "Bhavna",
    "Chetan",
    "Deepa",
    "Dev",
    "Divya",
    "Farhan",
    "Gauri",
    "Harsh",
    "Isha",
    "Ishaan",
    "Jaya",
    "Karan",
    "Kavya",
    "Kiran",
    "Lakshmi",
    "Manish",
    "Meera",
    "Mohan",
    "Nandini",
    "Neel",
    "Nisha",
    "Om",
    "Pallavi",
    "Pranav",
    "Priya",
    "Rahul",
    "Rekha",
    "Rohan",
    "Saanvi",
    "Sameer",
    "Sana",
    "Sanjay",
    "Shreya",
    "Siddharth",
    "Sneha",
    "Tanvi",
    "Tarun",
    "Uma",
    "Varun",
    "Vidya",
    "Vikram",
    "Yash",
    "Zoya",
    "Anil",
    "Bina",
    "Chitra",
    "Dinesh",
    "Esha",
    "Gopal",
    "Hema",
    "Imran",
    "Jatin",
    "Kriti",
    "Lalit",
    "Maya",
    "Naveen",
    "Ojas",
    "Pooja",
    "Qadir",
    "Ritu",
    "Suresh",
    "Tara",
    "Uday",
    "Veena",
    "Wasim",
]
LAST_NAMES = [
    "Sharma",
    "Reddy",
    "Iyer",
    "Nair",
    "Gupta",
    "Rao",
    "Patel",
    "Menon",
    "Das",
    "Kulkarni",
    "Joshi",
    "Pillai",
    "Verma",
    "Singh",
    "Banerjee",
    "Chatterjee",
    "Desai",
    "Shetty",
    "Kapoor",
    "Malhotra",
    "Mehta",
    "Naidu",
    "Pandey",
    "Qureshi",
    "Saxena",
    "Thakur",
    "Varma",
    "Bhat",
    "Chauhan",
    "Dutta",
    "Fernandes",
    "Ghosh",
    "Hegde",
    "Jain",
    "Kamath",
    "Lobo",
    "Mishra",
    "Mukherjee",
    "Prasad",
    "Rathore",
    "Sinha",
    "Tiwari",
    "Venkatesh",
    "Yadav",
    "Agarwal",
    "Bose",
    "Chopra",
    "Dubey",
    "Goel",
    "Khan",
]


def load_yaml(name: str, data_dir: Path = DATA_DIR) -> dict[str, Any]:
    return dict(yaml.safe_load((data_dir / name).read_text(encoding="utf-8")))


def largest_remainder(weights: dict[str, float], n: int) -> dict[str, int]:
    """Split n into integer parts proportional to weights (ties broken by key order)."""
    total = sum(weights.values())
    raw = {k: n * w / total for k, w in weights.items()}
    out = {k: int(v) for k, v in raw.items()}
    rest = n - sum(out.values())
    for k in sorted(raw, key=lambda k: (-(raw[k] - out[k]), list(weights).index(k)))[:rest]:
        out[k] += 1
    return out


def interleave(counts: dict[str, int]) -> list[str]:
    """Evenly spread keys by quota, e.g. {a:2,b:1} -> [a,b,a]. Deterministic."""
    n = sum(counts.values())
    placed = dict.fromkeys(counts, 0)
    seq: list[str] = []
    for i in range(n):
        key = max(
            counts, key=lambda k: (counts[k] * (i + 1) / n - placed[k], -list(counts).index(k))
        )
        placed[key] += 1
        seq.append(key)
    return seq


# --------------------------------------------------------------------------- employees


@dataclass
class MasterData:
    employees: list[Employee]
    teams: list[Team]
    roles: list[RoleAssignment]
    personas: dict[str, str]


def _rand_date(rng: random.Random, y0: int, y1: int, cap: date) -> date:
    start, end = date(y0, 1, 1), min(date(y1, 12, 31), cap)
    return start + timedelta(days=rng.randint(0, (end - start).days))


def generate_master(facts: dict[str, Any]) -> MasterData:
    rng = random.Random(facts["meta"]["seed"])
    as_of = date.fromisoformat(facts["meta"]["as_of"])
    offices = {o["id"]: o for o in facts["offices"]}
    bands = facts["compensation"]["ctc_band_inr"]
    step = facts["compensation"]["ctc_rounding_inr"]
    total = sum(sum(d["grades"].values()) for d in facts["departments"].values())
    names = rng.sample([(f, la) for f in FIRST_NAMES for la in LAST_NAMES], total)

    # Pass 1: allocate IDs in a stable order (department order, then grade high -> low).
    slots: list[tuple[str, str]] = []
    for dept, d in facts["departments"].items():
        for g in GRADES_DESC:
            slots += [(dept, g)] * d["grades"][g]
    ids = [f"SCE-{i:04d}" for i in range(1, len(slots) + 1)]
    by_dept: dict[str, dict[str, list[str]]] = {}
    for eid, (dept, g) in zip(ids, slots, strict=True):
        by_dept.setdefault(dept, {}).setdefault(g, []).append(eid)
    ceo = by_dept["executive"]["L5"][0]

    teams: list[Team] = []
    manager: dict[str, str | None] = {}
    team_of: dict[str, str] = {}
    office_of: dict[str, str] = {}
    for dept, grades in by_dept.items():
        code = DEPT_CODE[dept]
        head = grades["L5"][0]
        l4s, l3s = grades.get("L4", []), grades.get("L3", [])
        lead_team = f"TM-{code}-LD"
        teams.append(
            Team(
                team_id=lead_team,
                department=dept,
                name=f"{code} Leadership",
                lead_id=head,
                office="HYD",
                kind="leadership",
            )
        )
        manager[head] = None if head == ceo else ceo
        for i, e in enumerate([head, *l4s]):
            team_of[e], office_of[e] = lead_team, ("HYD" if i % 3 != 2 else "BLR")
        for e in l4s:
            manager[e] = head
        office_seq = interleave(largest_remainder(facts["office_weights"], len(l3s))) if l3s else []
        rng.shuffle(office_seq)
        for t, lead in enumerate(l3s):
            tid = f"TM-{code}-{t + 1:02d}"
            teams.append(
                Team(
                    team_id=tid,
                    department=dept,
                    name=f"{code} Delivery {t + 1:02d}",
                    lead_id=lead,
                    office=office_seq[t],
                    kind="delivery",
                )
            )
            team_of[lead], office_of[lead] = tid, office_seq[t]
            manager[lead] = l4s[t % len(l4s)] if l4s else head
        for i, e in enumerate(grades.get("L2", []) + grades.get("L1", [])):
            t = i % len(l3s)
            team_of[e], office_of[e] = f"TM-{code}-{t + 1:02d}", office_seq[t]
            manager[e] = l3s[t]

    employees: list[Employee] = []
    for idx, (eid, (dept, g)) in enumerate(zip(ids, slots, strict=True)):
        first, last = names[idx]
        if dept == "executive":
            title = (
                facts["departments"][dept]["head_title"]
                if g == "L5"
                else facts["executive_l4_titles"][by_dept[dept]["L4"].index(eid)]
            )
        else:
            title = (
                facts["departments"][dept]["head_title"]
                if g == "L5"
                else facts["job_titles"][dept][g]
            )
        lo, hi = bands[g]
        off = offices[office_of[eid]]
        employees.append(
            Employee(
                employee_id=eid,
                full_name=f"{first} {last}",
                email=f"{first}.{last}.{eid[-4:]}@{facts['company']['domain']}".lower(),
                department=dept,
                grade=g,
                title=title,
                team_id=team_of[eid],
                manager_id=manager[eid],
                office=off["id"],
                region=off["region"],
                payroll_currency=off["currency"],
                join_date=_rand_date(rng, *JOIN_RANGE[g], cap=as_of),
                annual_ctc_inr=rng.randint(lo // step, hi // step) * step,
            )
        )
    # Intentional trap: two different people share a full name (different IDs/departments).
    twin_src = next(e for e in employees if e.department == "finance" and e.grade == "L1")
    twin_idx = next(i for i, e in enumerate(employees) if e.department == "it" and e.grade == "L1")
    tw = employees[twin_idx]
    first, last = twin_src.full_name.split(" ", 1)
    employees[twin_idx] = tw.model_copy(
        update={
            "full_name": twin_src.full_name,
            "email": f"{first}.{last}.{tw.employee_id[-4:]}@{facts['company']['domain']}".lower(),
        }
    )

    roles, personas = _assign_roles(employees)
    return MasterData(employees, teams, roles, personas)


def _assign_roles(emps: list[Employee]) -> tuple[list[RoleAssignment], dict[str, str]]:
    def first(dept: str, grade: str, nth: int = 0) -> Employee:
        return [e for e in emps if e.department == dept and e.grade == grade][nth]

    expiry = date(2027, 3, 31)
    roles: list[RoleAssignment] = []
    for dept in ("it", "operations", "finance", "sales", "hr", "legal", "admin", "executive"):
        roles.append(
            RoleAssignment(
                employee_id=first(dept, "L5").employee_id,
                role="department_head",
                scope=dept,
                rationale="Designated head of department",
            )
        )
        if dept != "executive":
            roles.append(
                RoleAssignment(
                    employee_id=first(dept, "L4").employee_id,
                    role="delegated_reviewer",
                    scope=dept,
                    expires_on=expiry,
                    rationale="Independent reviewer for head-uploaded documents",
                )
            )
    roles += [
        RoleAssignment(
            employee_id=first("it", "L3").employee_id,
            role="system_admin",
            scope="global",
            rationale="Account and settings administration; no default content access",
        ),
        RoleAssignment(
            employee_id=first("it", "L2").employee_id,
            role="knowledge_admin",
            scope="global",
            rationale="Ingestion jobs and indexes; masked metadata only",
        ),
        RoleAssignment(
            employee_id=first("legal", "L3").employee_id,
            role="security_auditor",
            scope="global",
            rationale="Sanitized security events only",
        ),
    ]
    for dept in ("executive", "hr", "finance"):  # CEO, CHRO, CFO named grants
        roles.append(
            RoleAssignment(
                employee_id=first(dept, "L5").employee_id,
                role="exec_comp_reader",
                scope="executive",
                expires_on=expiry,
                rationale="Named grant for executive compensation (restricted)",
            )
        )
    # Phase 5: explicit structured-data grants (auth/data_access.py). Grade/department never imply
    # whole-dataset access; these named, expiring grants do (spec 01-B row/field examples).
    data_grants = (
        ("finance", "L5", 0, ("expense_claims", "budgets", "invoices", "payroll")),  # CFO
        ("finance", "L3", 0, ("expense_claims", "invoices")),  # Finance operations manager
        ("hr", "L5", 0, ("payroll", "leave_records")),  # CHRO
        ("executive", "L5", 0, ("budgets", "invoices", "sales_pipeline", "payroll_summary")),
        ("it", "L5", 0, ("it_tickets", "it_assets")),  # Head of IT owns service-desk data
    )
    for dept, grade, nth, datasets in data_grants:
        for ds in datasets:
            roles.append(
                RoleAssignment(
                    employee_id=first(dept, grade, nth).employee_id,
                    role="data_reader",
                    scope=ds,
                    expires_on=expiry,
                    rationale=f"Named structured-data grant: all rows of {ds}",
                )
            )
    personas = {
        "employee_it_l1": first("it", "L1", 1).employee_id,
        "senior_sales_l2": first("sales", "L2").employee_id,
        "manager_finance_l3": first("finance", "L3").employee_id,
        "manager_operations_l3": first("operations", "L3").employee_id,
        "delegated_reviewer_finance_l4": first("finance", "L4").employee_id,
        "head_finance_cfo": first("finance", "L5").employee_id,
        "head_operations_services": first("operations", "L5").employee_id,
        "head_hr_chro": first("hr", "L5").employee_id,
        "ceo": first("executive", "L5").employee_id,
        "system_admin": first("it", "L3").employee_id,
        "knowledge_admin": first("it", "L2").employee_id,
        "security_auditor": first("legal", "L3").employee_id,
    }
    return roles, personas


# --------------------------------------------------------------------------- corpus plan

SCOPE_TO_CLASS = {
    "public": "public",
    "employee_wide": "internal",
    "department_team": "confidential",
    "named_sensitive": "restricted",
}
SENSITIVE_TYPES = (
    "payroll_register",
    "board_metrics",
    "executive_strategy",
    "payroll_policy",
    "leave_register",
    "budget_report",
    "org_chart",
    "contract",
)
CURRENT_FORMAT_PREF = ("pdf", "docx", "html", "text", "pptx", "scan")
OLD_FORMAT_PREF = ("scan", "pdf", "docx", "text", "html", "pptx")
POLICY_SCOPE = {
    "internal": "employee_wide",
    "confidential": "department_team",
    "restricted": "named_sensitive",
    "public": "public",
}


def build_corpus_plan(
    spec: dict[str, Any], authority: dict[str, Any], registry: dict[str, Any]
) -> list[CorpusPlanItem]:
    owners = list(spec["owner_source"])
    taxonomy = authority["owner_taxonomy"]
    rows: list[dict[str, Any]] = []
    # 1. owner x source x format cells via even interleaving per source.
    for src, fmts in spec["source_format"].items():
        owner_seq = interleave(
            {o: spec["owner_source"][o][src] for o in owners if spec["owner_source"][o][src]}
        )
        for owner, fmt in zip(owner_seq, interleave(fmts), strict=True):
            rows.append({"owner": owner, "source_type": src, "format": fmt})
    rows.sort(key=lambda r: (owners.index(r["owner"]), r["source_type"], r["format"]))

    # 2. doc types: dataset if generated from data or tabular; otherwise a document type.
    cyc: Counter[tuple[str, str]] = Counter()
    for r in rows:
        if r["source_type"] == "external":
            r["doc_type"] = "external_reference"
            continue
        kind = (
            "dataset"
            if r["source_type"] == "python" or r["format"] in ("xlsx", "csv")
            else "document"
        )
        types = [
            t
            for t, v in taxonomy.items()
            if v["owner"] == r["owner"] and v["kind"] == kind and not v.get("public_ok")
        ]
        r["doc_type"] = types[cyc[(r["owner"], kind)] % len(types)]
        cyc[(r["owner"], kind)] += 1

    # 3. policy versions take document slots of their owner first (scope reserved from quota).
    quota = {o: dict(q) for o, q in spec["scope_quota"].items()}
    for r in rows:
        if r["source_type"] == "external":
            r["access_scope"] = "public"
            quota[r["owner"]]["public"] -= 1
    for pol in registry["policies"]:
        for ver in sorted(pol["versions"], key=lambda v: v["version"], reverse=True):
            pref = CURRENT_FORMAT_PREF if ver["status"] != "superseded" else OLD_FORMAT_PREF
            free = [
                r
                for r in rows
                if r["owner"] == pol["owner"]
                and "access_scope" not in r
                and r["source_type"] in ("rich", "template")
                and r["format"] in pref
            ]
            r = min(free, key=lambda r: (r["doc_type"] != pol["doc_type"], pref.index(r["format"])))
            scope = POLICY_SCOPE[pol["classification"]]
            r.update(
                doc_type=pol["doc_type"],
                policy_id=pol["id"],
                policy_version=ver["version"],
                version_status=ver["status"],
                access_scope=scope,
            )
            quota[r["owner"]][scope] -= 1

    # 4. remaining scopes: sensitive doc types first get named_sensitive, rest interleaved.
    for owner in owners:
        rest = [r for r in rows if r["owner"] == owner and "access_scope" not in r]
        rest.sort(
            key=lambda r: (r["doc_type"] not in SENSITIVE_TYPES, r["source_type"], r["format"])
        )
        q = quota[owner]
        named = q.pop("named_sensitive")
        for r in rest[:named]:
            r["access_scope"] = "named_sensitive"
        # Public slots go to documents (collateral, brochures), never to internal datasets.
        remaining = rest[named:]
        public = q.pop("public")
        by_doc = sorted(
            remaining, key=lambda r: r["source_type"] == "python" or r["format"] in ("xlsx", "csv")
        )
        public_types = [
            t for t, v in taxonomy.items() if v["owner"] == owner and v.get("public_ok")
        ]
        for r in by_doc[:public]:
            r["access_scope"] = "public"
            r["doc_type"] = public_types[0]
        remaining = [r for r in remaining if "access_scope" not in r]
        for r, scope in zip(remaining, interleave({k: v for k, v in q.items() if v}), strict=True):
            r["access_scope"] = scope
    for r in rows:
        r["classification"] = SCOPE_TO_CLASS[r["access_scope"]]
    # Intentional quarantine traps: unlabelled legacy scans.
    legacy = [
        r
        for r in rows
        if r["format"] == "scan"
        and r["access_scope"] == "department_team"
        and not r.get("policy_id")
    ][: spec["unknown_classification_items"]]
    for r in legacy:
        r.update(classification="unknown", planned_status="quarantine")

    for i, r in enumerate(rows, start=1):
        r["item_id"] = f"DOC-{i:03d}"
    _assign_phases(rows, spec)
    return [CorpusPlanItem(**r) for r in rows]


def _assign_phases(rows: list[dict[str, Any]], spec: dict[str, Any]) -> None:
    # P1 must show a superseded/current pair: the travel per-diem policy (key version trap).
    for r in rows:
        if r.get("policy_id") == "POL-FIN-TRAVEL":
            r["target_phase"] = "P1"
    for phase in ("P1", "P3"):
        for fmt, n in spec["phase_format_quota"][phase].items():
            have = sum(1 for r in rows if r.get("target_phase") == phase and r["format"] == fmt)
            for _ in range(max(0, n - have)):
                chosen = [r for r in rows if r.get("target_phase") in ("P1", "P3")]
                src_cov = Counter(r["source_type"] for r in chosen)
                own_cov = Counter(r["owner"] for r in chosen)
                scope_cov = Counter(r["access_scope"] for r in chosen)
                cands = [r for r in rows if "target_phase" not in r and r["format"] == fmt]
                best = min(
                    cands,
                    key=lambda r: (
                        src_cov[r["source_type"]],
                        own_cov[r["owner"]],
                        scope_cov[r["access_scope"]],
                        r["item_id"],
                    ),
                )
                best["target_phase"] = phase
    for r in rows:
        r.setdefault("target_phase", "P5")


def write_master_csvs(md: MasterData, out_dir: Path) -> dict[Path, int]:
    """Write employees/teams/role_assignments CSVs (used by the seed CLI and test fixtures)."""
    import csv

    out_dir.mkdir(parents=True, exist_ok=True)
    files: dict[Path, list[Any]] = {
        out_dir / "employees.csv": list(md.employees),
        out_dir / "teams.csv": list(md.teams),
        out_dir / "role_assignments.csv": list(md.roles),
    }
    for path, rows in files.items():
        fields = list(type(rows[0]).model_fields)
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
            w.writeheader()
            for r in rows:
                w.writerow(
                    {k: ("" if v is None else v) for k, v in r.model_dump(mode="json").items()}
                )
    return {p: len(r) for p, r in files.items()}
