"""Validation of facts, authority model, policy registry, master data and corpus plan.

Each check appends a human-readable error; an empty list means the gate passes. Checks are
deliberately explicit (counts, foreign keys, cycles, marginals) so failures are easy to read.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any

from shank_assistant.structured.schemas import CorpusPlanItem, Employee, RoleAssignment, Team

SPEC_GRADE_TOTALS = {"L1": 311, "L2": 98, "L3": 57, "L4": 26, "L5": 8}  # spec 01-A table


def _versioned_lists(node: Any, path: str = "") -> list[tuple[str, list[dict[str, Any]]]]:
    """Find every list of dicts carrying effective_from (versioned facts)."""
    found: list[tuple[str, list[dict[str, Any]]]] = []
    if isinstance(node, dict):
        for k, v in node.items():
            found += _versioned_lists(v, f"{path}.{k}" if path else k)
    elif (
        isinstance(node, list)
        and node
        and all(isinstance(x, dict) and "effective_from" in x for x in node)
    ):
        found.append((path, node))
    return found


def _has_key(facts: dict[str, Any], dotted: str) -> bool:
    node: Any = facts
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return False
        node = node[part]
    return True


def validate_facts(facts: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    depts = facts["departments"]
    total = sum(sum(d["grades"].values()) for d in depts.values())
    if total != facts["company"]["employees_active"] or total != 500:
        errs.append(f"department headcount sums to {total}, expected 500")
    for g, want in SPEC_GRADE_TOTALS.items():
        got = sum(d["grades"][g] for d in depts.values())
        if got != want:
            errs.append(f"grade {g} total {got} != spec {want}")
    for name, d in depts.items():
        if d["grades"]["L5"] != 1:
            errs.append(f"{name}: must have exactly one L5 head")
    if abs(sum(facts["office_weights"].values()) - 1.0) > 1e-9:
        errs.append("office_weights must sum to 1")
    versioned = _versioned_lists(facts)
    for path, versions in versioned:
        dates = [v["effective_from"] for v in versions]
        if dates != sorted(dates, reverse=True) or len(set(dates)) != len(dates):
            errs.append(f"{path}: versions must be unique and newest-first")
    if len(versioned) < 10:
        errs.append(f"only {len(versioned)} versioned rules; spec requires >= 10 version pairs")
    return errs


def validate_registry(
    registry: dict[str, Any], facts: dict[str, Any], authority: dict[str, Any]
) -> list[str]:
    errs: list[str] = []
    depts = set(authority["departments"])
    ids = [p["id"] for p in registry["policies"]]
    if len(ids) != len(set(ids)):
        errs.append("duplicate policy IDs")
    for p in registry["policies"]:
        if p["owner"] not in depts or any(c not in depts for c in p.get("co_owners", [])):
            errs.append(f"{p['id']}: unknown owner/co-owner")
        if p["doc_type"] not in authority["owner_taxonomy"]:
            errs.append(f"{p['id']}: unknown doc_type {p['doc_type']}")
        for k in p["facts_keys"]:
            if not _has_key(facts, k):
                errs.append(f"{p['id']}: facts key '{k}' not found")
        if sum(v["status"] == "current" for v in p["versions"]) != 1:
            errs.append(f"{p['id']}: exactly one current version required")
    if sum(len(p["versions"]) >= 2 for p in registry["policies"]) < 10:
        errs.append("fewer than 10 versioned policies in registry")
    for dt, v in authority["owner_taxonomy"].items():
        if not v["owner"].startswith("<") and v["owner"] not in depts:
            errs.append(f"taxonomy {dt}: unknown owner {v['owner']}")
    return errs


def validate_master(
    emps: list[Employee],
    teams: list[Team],
    roles: list[RoleAssignment],
    personas: dict[str, str],
    facts: dict[str, Any],
) -> list[str]:
    errs: list[str] = []
    by_id = {e.employee_id: e for e in emps}
    if len(emps) != 500 or len(by_id) != 500:
        errs.append(f"expected 500 unique employees, got {len(emps)} rows / {len(by_id)} ids")
    if len({e.email for e in emps}) != len(emps):
        errs.append("duplicate emails")
    counts = Counter((e.department, e.grade) for e in emps)
    for dept, d in facts["departments"].items():
        for g, n in d["grades"].items():
            if counts[(dept, g)] != n:
                errs.append(f"{dept}/{g}: {counts[(dept, g)]} != {n}")
    ceos = [e for e in emps if e.manager_id is None]
    if len(ceos) != 1 or ceos[0].department != "executive" or ceos[0].grade != "L5":
        errs.append("exactly one root (the CEO) expected")
    as_of = date.fromisoformat(facts["meta"]["as_of"])
    bands = facts["compensation"]["ctc_band_inr"]
    team_ids = {t.team_id: t for t in teams}
    for e in emps:
        if e.manager_id is not None:
            m = by_id.get(e.manager_id)
            if m is None:
                errs.append(f"{e.employee_id}: unknown manager")
                continue
            if m.department != e.department and not (e.grade == "L5" and m is ceos[0]):
                errs.append(f"{e.employee_id}: cross-department manager")
        seen: set[str] = set()
        cur: Employee | None = e
        while cur is not None and cur.manager_id is not None:  # cycle check
            if cur.employee_id in seen or len(seen) > 10:
                errs.append(f"{e.employee_id}: reporting cycle")
                break
            seen.add(cur.employee_id)
            cur = by_id.get(cur.manager_id)
        lo, hi = bands[e.grade]
        if not lo <= e.annual_ctc_inr <= hi:
            errs.append(f"{e.employee_id}: CTC outside band")
        if e.join_date > as_of:
            errs.append(f"{e.employee_id}: join date after as_of")
        t = team_ids.get(e.team_id)
        if t is None or t.department != e.department:
            errs.append(f"{e.employee_id}: invalid team")
    for t in teams:
        lead = by_id.get(t.lead_id)
        want = ("L5",) if t.kind == "leadership" else ("L3",)
        if lead is None or lead.grade not in want or lead.department != t.department:
            errs.append(f"{t.team_id}: invalid lead")
    for r in roles:
        holder = by_id.get(r.employee_id)
        if holder is None:
            errs.append(f"role {r.role}: unknown employee")
        elif r.role == "department_head" and (holder.grade != "L5" or holder.department != r.scope):
            errs.append(f"{r.employee_id}: department_head must be the L5 of {r.scope}")
    if len({r.scope for r in roles if r.role == "department_head"}) != 8:
        errs.append("every department needs exactly one department_head role")
    for key, eid in personas.items():
        if eid not in by_id:
            errs.append(f"persona {key}: unknown employee")
    dup_names = [n for n, c in Counter(e.full_name for e in emps).items() if c > 1]
    if len(dup_names) != 1:
        errs.append(f"expected exactly 1 intentional duplicate name, found {len(dup_names)}")
    return errs


def validate_corpus_plan(
    items: list[CorpusPlanItem],
    spec: dict[str, Any],
    registry: dict[str, Any],
    authority: dict[str, Any],
) -> list[str]:
    errs: list[str] = []
    tax = authority["owner_taxonomy"]
    for i in items:
        if i.doc_type not in tax:
            errs.append(f"{i.item_id}: unknown doc_type {i.doc_type}")
        elif (
            i.classification == "public"
            and i.source_type != "external"
            and not tax[i.doc_type].get("public_ok")
        ):
            errs.append(f"{i.item_id}: {i.doc_type} may not be planned as public")

    def check(label: str, got: Counter[Any], want: dict[Any, int]) -> None:
        if dict(got) != {k: v for k, v in want.items() if v}:
            errs.append(f"{label}: {dict(got)} != {want}")

    if len(items) != spec["total_items"] or len({i.item_id for i in items}) != len(items):
        errs.append("corpus plan must have 180 unique items")
    check("owner totals", Counter(i.owner for i in items), spec["expected_owner_totals"])
    check("source totals", Counter(i.source_type for i in items), spec["expected_source_totals"])
    check("format totals", Counter(i.format for i in items), spec["expected_format_totals"])
    check("scope totals", Counter(i.access_scope for i in items), spec["expected_scope_totals"])
    for o, row in spec["owner_source"].items():
        check(f"owner_source[{o}]", Counter(i.source_type for i in items if i.owner == o), row)
    for s, row in spec["source_format"].items():
        check(f"source_format[{s}]", Counter(i.format for i in items if i.source_type == s), row)
    if any(i.source_type == "external" and i.classification != "public" for i in items):
        errs.append("external references must be public")
    classes = {i.classification for i in items}
    if classes != {"public", "internal", "confidential", "restricted", "unknown"}:
        errs.append(f"all five classifications must be represented, got {sorted(classes)}")
    if sum(i.classification == "unknown" for i in items) != spec["unknown_classification_items"]:
        errs.append("unknown-classification quarantine count mismatch")
    phases = Counter(i.target_phase for i in items)
    if phases["P1"] != 20 or phases["P1"] + phases["P3"] != 60:
        errs.append(f"phase targets wrong: {dict(phases)} (need P1=20, P1+P3=60)")
    p1 = [i for i in items if i.target_phase == "P1"]
    if {i.format for i in p1} != set(spec["expected_format_totals"]):
        errs.append("P1 must cover every format")
    if {i.source_type for i in p1} != set(spec["expected_source_totals"]):
        errs.append("P1 must cover every source type")
    if not {"superseded", "current"} <= {i.version_status for i in p1}:
        errs.append("P1 must include an old/current version pair")
    if not any(i.classification == "restricted" for i in p1):
        errs.append("P1 must include a restricted (ACL) example")
    planned = {(i.policy_id, i.policy_version) for i in items if i.policy_id}
    want = {(p["id"], v["version"]) for p in registry["policies"] for v in p["versions"]}
    if planned != want:
        errs.append(f"policy versions missing from plan: {sorted(want - planned)}")
    return errs
