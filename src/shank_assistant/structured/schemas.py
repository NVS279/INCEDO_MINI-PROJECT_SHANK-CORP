"""Canonical record schemas for the synthetic company master data and corpus plan.

IDs are stable and human-readable: employees `SCE-0001`, teams `TM-<DEPT>-NN` (`-LD` for a
department's leadership team), corpus items `DOC-001`. Pydantic validates every row on creation.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Department = Literal["it", "operations", "finance", "sales", "hr", "legal", "admin", "executive"]
Grade = Literal["L1", "L2", "L3", "L4", "L5"]
Office = Literal["HYD", "BLR", "PNQ", "SIN", "LON"]
SourceType = Literal["rich", "python", "template", "external"]
FormatType = Literal["pdf", "docx", "xlsx", "csv", "pptx", "html", "scan", "text"]
Scope = Literal["public", "employee_wide", "department_team", "named_sensitive"]
ClassLabel = Literal["public", "internal", "confidential", "restricted", "unknown"]
Phase = Literal["P1", "P3", "P5"]


class _Row(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Employee(_Row):
    employee_id: str = Field(pattern=r"^SCE-\d{4}$")
    full_name: str
    email: str = Field(pattern=r"^[a-z0-9.]+@shankcorp[.]example$")
    department: Department
    grade: Grade
    title: str
    team_id: str
    manager_id: str | None
    office: Office
    region: str
    payroll_currency: str
    join_date: date
    annual_ctc_inr: int = Field(gt=0)  # restricted field
    status: Literal["active"] = "active"
    synthetic: bool = True


class Team(_Row):
    team_id: str
    department: Department
    name: str
    lead_id: str
    office: Office
    kind: Literal["leadership", "delivery"]


class RoleAssignment(_Row):
    employee_id: str
    role: str
    scope: str  # department key or "global"
    expires_on: date | None = None
    granted_by: str = "seed"
    rationale: str


class CorpusPlanItem(_Row):
    item_id: str = Field(pattern=r"^DOC-\d{3}$")
    owner: Department
    source_type: SourceType
    format: FormatType
    doc_type: str
    access_scope: Scope
    classification: ClassLabel
    target_phase: Phase
    policy_id: str = ""
    policy_version: int | None = None
    version_status: str = ""
    planned_status: Literal["publish", "quarantine"] = "publish"
