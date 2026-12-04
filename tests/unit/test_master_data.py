"""Master data + corpus plan: determinism, gate validation and negative (mutation) checks."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from shank_assistant.structured.master_data import (
    MasterData,
    build_corpus_plan,
    generate_master,
    interleave,
    largest_remainder,
    load_yaml,
)
from shank_assistant.structured.validation import (
    validate_corpus_plan,
    validate_facts,
    validate_master,
    validate_registry,
)


@pytest.fixture(scope="module")
def inputs() -> dict[str, Any]:
    return {
        n: load_yaml(f"{n}.yaml")
        for n in ("facts", "authority", "policy_registry", "corpus_plan_spec")
    }


@pytest.fixture(scope="module")
def master(inputs: dict[str, Any]) -> MasterData:
    return generate_master(inputs["facts"])


def test_helpers() -> None:
    assert largest_remainder({"a": 0.5, "b": 0.3, "c": 0.2}, 7) == {"a": 4, "b": 2, "c": 1}
    assert interleave({"a": 2, "b": 1}) == ["a", "b", "a"]


def test_inputs_validate(inputs: dict[str, Any]) -> None:
    assert validate_facts(inputs["facts"]) == []
    assert validate_registry(inputs["policy_registry"], inputs["facts"], inputs["authority"]) == []


def test_master_valid_and_deterministic(inputs: dict[str, Any], master: MasterData) -> None:
    assert (
        validate_master(
            master.employees, master.teams, master.roles, master.personas, inputs["facts"]
        )
        == []
    )
    again = generate_master(inputs["facts"])
    assert again.employees == master.employees and again.roles == master.roles


def test_grade_is_not_authority(master: MasterData) -> None:
    by_id = {e.employee_id: e for e in master.employees}
    admins = [r for r in master.roles if r.role in ("system_admin", "knowledge_admin")]
    assert admins and all(by_id[r.employee_id].grade != "L5" for r in admins)
    l5_without_head_role = {e.employee_id for e in master.employees if e.grade == "L5"} - {
        r.employee_id for r in master.roles if r.role == "department_head"
    }
    assert l5_without_head_role == set()  # heads are explicit role grants, checked by validator


def test_corpus_plan_valid_and_deterministic(inputs: dict[str, Any]) -> None:
    args = (inputs["corpus_plan_spec"], inputs["authority"], inputs["policy_registry"])
    plan = build_corpus_plan(*args)
    assert (
        validate_corpus_plan(
            plan, inputs["corpus_plan_spec"], inputs["policy_registry"], inputs["authority"]
        )
        == []
    )
    assert build_corpus_plan(*args) == plan


def test_validator_catches_wrong_headcount(inputs: dict[str, Any]) -> None:
    facts = copy.deepcopy(inputs["facts"])
    facts["departments"]["finance"]["grades"]["L1"] += 1
    assert any("500" in e or "L1" in e for e in validate_facts(facts))


def test_validator_catches_reporting_cycle(inputs: dict[str, Any], master: MasterData) -> None:
    emps = list(master.employees)
    head = next(i for i, e in enumerate(emps) if e.grade == "L5" and e.department == "it")
    l4 = next(e for e in emps if e.manager_id == emps[head].employee_id)
    emps[head] = emps[head].model_copy(update={"manager_id": l4.employee_id})
    errs = validate_master(emps, master.teams, master.roles, master.personas, inputs["facts"])
    assert any("cycle" in e for e in errs)


def test_validator_catches_forged_head_role(inputs: dict[str, Any], master: MasterData) -> None:
    l1 = next(e for e in master.employees if e.grade == "L1" and e.department == "operations")
    roles = [
        *master.roles,
        master.roles[0].model_copy(update={"employee_id": l1.employee_id, "scope": "finance"}),
    ]
    errs = validate_master(master.employees, master.teams, roles, master.personas, inputs["facts"])
    assert any("department_head must be the L5" in e for e in errs)


def test_validator_catches_dataset_marked_public(inputs: dict[str, Any]) -> None:
    spec, auth, reg = inputs["corpus_plan_spec"], inputs["authority"], inputs["policy_registry"]
    plan = build_corpus_plan(spec, auth, reg)
    i = next(k for k, p in enumerate(plan) if p.doc_type == "payroll_register")
    plan[i] = plan[i].model_copy(update={"classification": "public"})
    assert any(
        "may not be planned as public" in e for e in validate_corpus_plan(plan, spec, reg, auth)
    )
