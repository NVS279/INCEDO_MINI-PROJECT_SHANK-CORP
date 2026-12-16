"""Row- and field-level authorization for structured business data (Phase 5, spec 01-B / 02-D).

Deterministic code, never a prompt: the SQL sandbox materializes ONLY the rows and columns this
module returns, so neither a template nor an LLM-written query can widen access (appending WHERE
to model SQL is explicitly not the control). Rules (ADR 0020):

  * Self-service: everyone sees their OWN rows (own claims, own payslips, own tickets/assets/leave).
  * Team managers (team_mgmt:<team>) see their teams' rows where the dataset is team-scoped.
  * Department heads (dept_head:<dept>) see their department's rows — not other departments, and not
    individual payroll (only the suppressed payroll_summary of their department).
  * Whole-dataset access only via a named, expiring grant role:data_reader:<dataset>.
  * Field rules: compensation never appears in `directory`; `it_assets.cost_inr` only for IT /
    Finance readers; `expense_claims.exception_code` (audit field) only for Finance readers and
    department heads.
  * Aggregate privacy: payroll_summary cells with fewer than MIN_GROUP people are suppressed, plus
    complementary suppression so a department total cannot be differenced back to a hidden cell.
Unknown datasets and users without any scope are DENIED (deny by default).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from shank_assistant.auth.identity import Directory, UserContext

MIN_GROUP = 5


class RowKind(Enum):
    ALL = "all"
    EMPLOYEES = "employees"  # filter subject column to an employee-id set
    DEPARTMENTS = "departments"  # filter department column to a set
    NONE = "none"


@dataclass(frozen=True)
class DatasetDef:
    name: str
    columns: tuple[str, ...]
    subject_column: str | None  # employee-id column used for self/team scopes
    department_column: str | None
    classification: str  # internal | confidential | restricted
    restricted_columns: dict[str, str] = field(default_factory=dict)  # column -> required reader
    description: str = ""


@dataclass(frozen=True)
class DataScope:
    dataset: str
    kind: RowKind
    values: frozenset[str]
    columns: tuple[str, ...]
    basis: str  # human-readable reason (shown with SQL citations; no sensitive values)

    @property
    def allowed(self) -> bool:
        return self.kind is not RowKind.NONE and bool(self.columns)


DATASETS: dict[str, DatasetDef] = {
    d.name: d
    for d in (
        DatasetDef(
            "directory",
            (
                "employee_id",
                "full_name",
                "department",
                "grade",
                "title",
                "team_id",
                "manager_id",
                "office",
                "join_date",
            ),
            None,
            None,
            "internal",
            description="Employee directory (employee-wide; no compensation).",
        ),
        DatasetDef(
            "payroll",
            (
                "employee_id",
                "department",
                "grade",
                "office",
                "pay_month",
                "pay_currency",
                "gross_local",
                "gross_inr",
            ),
            "employee_id",
            "department",
            "restricted",
            description="Monthly gross pay (restricted: own rows or named payroll grant).",
        ),
        DatasetDef(
            "payroll_summary",
            (
                "department",
                "grade",
                "headcount",
                "total_monthly_gross_inr",
                "avg_monthly_gross_inr",
                "suppressed",
            ),
            None,
            "department",
            "confidential",
            description="Department x grade payroll aggregates, Nov 2026 (small cells suppressed).",
        ),
        DatasetDef(
            "expense_claims",
            (
                "claim_id",
                "employee_id",
                "department",
                "team_id",
                "office",
                "category",
                "expense_date",
                "submitted_date",
                "fiscal_quarter",
                "amount_inr",
                "receipt_attached",
                "status",
                "approver_level",
                "exception_code",
            ),
            "employee_id",
            "department",
            "confidential",
            restricted_columns={"exception_code": "audit"},
            description="Expense claims FY2026-27 (Apr-Nov 2026).",
        ),
        DatasetDef(
            "budgets",
            (
                "department",
                "fiscal_year",
                "fiscal_quarter",
                "budget_line",
                "budget_inr",
                "actual_inr",
            ),
            None,
            "department",
            "confidential",
            description="Department budget vs actual by quarter (Q3 = Oct-Nov; Q4 not started).",
        ),
        DatasetDef(
            "it_tickets",
            (
                "ticket_id",
                "opened_date",
                "fiscal_quarter",
                "priority",
                "category",
                "office",
                "requester_id",
                "requester_department",
                "assignee_id",
                "status",
                "response_minutes",
                "resolution_hours",
                "sla_met",
            ),
            "requester_id",
            "requester_department",
            "internal",
            description="IT service desk tickets FY2026-27 (Apr-Nov 2026).",
        ),
        DatasetDef(
            "it_assets",
            (
                "asset_tag",
                "asset_type",
                "model",
                "office",
                "assigned_to",
                "department",
                "purchase_date",
                "cost_inr",
                "refresh_due",
                "lifecycle_status",
            ),
            "assigned_to",
            "department",
            "internal",
            restricted_columns={"cost_inr": "asset_cost"},
            description="IT hardware assets.",
        ),
        DatasetDef(
            "invoices",
            (
                "invoice_id",
                "project_id",
                "client",
                "issue_date",
                "due_date",
                "amount_inr",
                "status",
                "paid_date",
            ),
            None,
            None,
            "confidential",
            description="Client invoices for Operations projects.",
        ),
        DatasetDef(
            "sales_pipeline",
            (
                "opportunity_id",
                "account",
                "product_sku",
                "product",
                "stage",
                "probability_pct",
                "amount_inr",
                "weighted_amount_inr",
                "expected_close",
                "region",
                "owner_id",
            ),
            "owner_id",
            None,
            "internal",
            description="Sales pipeline Q2 FY2026-27.",
        ),
        DatasetDef(
            "leave_records",
            (
                "leave_id",
                "employee_id",
                "employee_name",
                "department",
                "leave_type",
                "start_date",
                "end_date",
                "days",
                "status",
                "approver_id",
            ),
            "employee_id",
            "department",
            "confidential",
            description="Leave register FY2026-27.",
        ),
        DatasetDef(
            "client_sla",
            (
                "client",
                "project_id",
                "support_plan",
                "month",
                "tickets",
                "responded_within_target",
                "attainment_pct",
                "service_credit_due",
            ),
            None,
            None,
            "internal",
            description="Client first-response attainment by month (employee-wide report).",
        ),
    )
}

# Datasets readable in full by every active employee (employee-wide internal reports).
EMPLOYEE_WIDE = frozenset({"directory", "client_sla"})
# Datasets where team managers see their teams' rows.
TEAM_SCOPED = frozenset({"expense_claims", "leave_records", "sales_pipeline"})
# Datasets where a department head sees their department's rows.
DEPT_SCOPED = frozenset(
    {"expense_claims", "budgets", "leave_records", "it_assets", "payroll_summary"}
)
# Datasets owned by a department whose head sees all rows.
OWNER_HEAD = {"sales_pipeline": "sales", "invoices": "finance"}
# Per-row self-service (own records).
SELF_SERVICE = frozenset(
    {"payroll", "expense_claims", "it_tickets", "it_assets", "leave_records", "sales_pipeline"}
)


def _reader(user: UserContext, dataset: str) -> bool:
    return f"role:data_reader:{dataset}" in user.principals


def _column_ok(user: UserContext, d: DatasetDef, column: str, kind: RowKind) -> bool:
    need = d.restricted_columns.get(column)
    if need is None:
        return True
    if need == "audit":  # Finance readers and department heads (department-scoped) only
        return _reader(user, "expense_claims") or any(
            p.startswith("dept_head:") for p in user.principals
        )
    if need == "asset_cost":
        return _reader(user, "it_assets") or "dept_head:finance" in user.principals
    return False


def resolve_scope(user: UserContext, dataset: str, directory: Directory) -> DataScope:
    """The rows/columns `user` may see in `dataset`. Union of grants; deny by default."""
    d = DATASETS.get(dataset)
    if d is None:
        return DataScope(dataset, RowKind.NONE, frozenset(), (), "unknown dataset")
    if dataset in EMPLOYEE_WIDE or _reader(user, dataset):
        why = "employee-wide dataset" if dataset in EMPLOYEE_WIDE else "named data grant"
        return _finish(user, d, RowKind.ALL, frozenset(), why)
    head_of = {p.split(":", 1)[1] for p in user.principals if p.startswith("dept_head:")}
    if OWNER_HEAD.get(dataset) in head_of:
        return _finish(user, d, RowKind.ALL, frozenset(), "owning department head")
    if dataset in DEPT_SCOPED and head_of and d.department_column:
        return _finish(user, d, RowKind.DEPARTMENTS, frozenset(head_of), "own department (head)")
    people: set[str] = set()
    basis: list[str] = []
    if dataset in SELF_SERVICE and d.subject_column:
        people.add(user.employee_id)
        basis.append("own records")
    teams = {p.split(":", 1)[1] for p in user.principals if p.startswith("team_mgmt:")}
    if dataset in TEAM_SCOPED and teams and d.subject_column:
        people.update(directory.members_of_teams(teams))
        basis.append("managed teams")
    if not people:
        return DataScope(dataset, RowKind.NONE, frozenset(), (), "no grant")
    return _finish(user, d, RowKind.EMPLOYEES, frozenset(people), " + ".join(basis))


def _finish(
    user: UserContext, d: DatasetDef, kind: RowKind, values: frozenset[str], basis: str
) -> DataScope:
    cols = tuple(c for c in d.columns if _column_ok(user, d, c, kind))
    return DataScope(d.name, kind, values, cols, basis)


def authorized_datasets(user: UserContext, directory: Directory) -> dict[str, DataScope]:
    out = {n: resolve_scope(user, n, directory) for n in DATASETS}
    return {n: s for n, s in out.items() if s.allowed}
