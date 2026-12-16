"""AST validation of a candidate query (spec 02-D) — the first of two independent SQL controls.

Accepts only the tested subset: ONE plain SELECT over authorized dataset names, optional inner/left
JOIN ... ON (bounded), WHERE / GROUP BY / HAVING / ORDER BY / LIMIT, and an allowlist of
expression nodes and functions. Everything else is rejected *before* execution: write/DDL,
PRAGMA/ATTACH, comments, multiple statements, subqueries, CTEs, UNION/INTERSECT/EXCEPT, window
functions, cross/comma joins, schema-qualified names (`main.t_payroll`), unknown functions,
tables or columns. The sandbox's SQLite authorizer re-enforces table/function rules underneath,
so a validator bug alone cannot expose unauthorized data.
"""

from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from shank_assistant.core.errors import ShankError


class SqlRejected(ShankError):
    """Query outside the allowed subset (message is safe to log; never echoes data)."""


ALLOWED_NODES: frozenset[type[exp.Expression]] = frozenset(
    {
        exp.Select,
        exp.From,
        exp.Where,
        exp.Group,
        exp.Having,
        exp.Order,
        exp.Ordered,
        exp.Limit,
        exp.Offset,
        exp.Alias,
        exp.Column,
        exp.Identifier,
        exp.Table,
        exp.TableAlias,
        exp.Join,
        exp.Star,
        exp.Literal,
        exp.Placeholder,  # bound parameters (trusted templates only; checked below)
        exp.Paren,
        exp.Neg,
        exp.Boolean,
        exp.Null,
        exp.And,
        exp.Or,
        exp.Not,
        exp.EQ,
        exp.NEQ,
        exp.GT,
        exp.GTE,
        exp.LT,
        exp.LTE,
        exp.In,
        exp.Between,
        exp.Like,
        exp.Is,
        exp.Add,
        exp.Sub,
        exp.Mul,
        exp.Div,
        exp.Distinct,
        exp.Case,
        exp.If,
        exp.Cast,
        exp.DataType,
        exp.Count,
        exp.Sum,
        exp.Avg,
        exp.Min,
        exp.Max,
        exp.Round,
        exp.Abs,
        exp.Coalesce,
        exp.Lower,
        exp.Upper,
        exp.Substring,
        exp.Length,
        exp.TimeToStr,  # strftime(...)
        exp.TsOrDsToTimestamp,  # strftime's date argument
        exp.Anonymous,  # only names in ANON_FUNCTIONS
    }
)
ANON_FUNCTIONS = frozenset({"total", "ifnull"})
# Functions SQLite itself may call for the allowed nodes (authorizer allowlist, lower-case).
SQLITE_FUNCTIONS = frozenset(
    {
        "count",
        "sum",
        "avg",
        "min",
        "max",
        "round",
        "abs",
        "coalesce",
        "lower",
        "upper",
        "substr",
        "substring",
        "length",
        "strftime",
        "total",
        "ifnull",
        "iif",
        "like",
    }
)


@dataclass(frozen=True)
class ValidatedQuery:
    sql: str  # normalized, LIMIT enforced
    datasets: tuple[str, ...]
    limit: int


def validate_sql(
    sql: str,
    allowed: dict[str, tuple[str, ...]],
    *,
    max_rows: int,
    max_joins: int,
    max_chars: int,
    allow_placeholders: bool,
) -> ValidatedQuery:
    """`allowed`: dataset -> columns visible to THIS user. Raises SqlRejected."""
    text = sql.strip()
    if not text or len(text) > max_chars:
        raise SqlRejected("query empty or too long")
    if "--" in text or "/*" in text or "*/" in text:
        raise SqlRejected("comments are not allowed")
    if text.endswith(";"):
        text = text[:-1]
    if ";" in text:
        raise SqlRejected("multiple statements are not allowed")
    try:
        trees = sqlglot.parse(text, read="sqlite")
    except ParseError as e:
        raise SqlRejected("query could not be parsed") from e
    if len(trees) != 1 or not isinstance(trees[0], exp.Select):
        raise SqlRejected("only a single SELECT statement is allowed")
    tree = trees[0]
    selects = 0
    for node in tree.walk():
        t = type(node)
        if t is exp.Select:
            selects += 1
        if t not in ALLOWED_NODES:
            raise SqlRejected(f"construct not allowed: {t.__name__}")
        if t is exp.Anonymous and str(node.name).lower() not in ANON_FUNCTIONS:
            raise SqlRejected(f"function not allowed: {node.name}")
    if selects != 1:
        raise SqlRejected("subqueries are not allowed")
    if not allow_placeholders and any(isinstance(n, exp.Placeholder) for n in tree.walk()):
        raise SqlRejected("placeholders are reserved for trusted templates")

    alias_to_ds: dict[str, str] = {}
    datasets: list[str] = []
    for tbl in tree.find_all(exp.Table):
        if tbl.args.get("db") or tbl.args.get("catalog"):
            raise SqlRejected("schema-qualified names are not allowed")
        name = str(tbl.name).lower()
        if name not in allowed:
            raise SqlRejected("dataset not available")
        datasets.append(name)
        alias_to_ds[str(tbl.alias_or_name).lower()] = name
    if not datasets:
        raise SqlRejected("a dataset is required")
    joins = tree.args.get("joins") or []
    if len(joins) > max_joins:
        raise SqlRejected("too many joins")
    for j in joins:
        on = j.args.get("on")
        if str(j.args.get("kind") or "").upper() in ("CROSS", "NATURAL") or on is None:
            raise SqlRejected("only JOIN ... ON is allowed")
        # A join must equate columns of two tables; `ON 1=1` is a disguised cross join.
        if not any(
            isinstance(eq.this, exp.Column)
            and isinstance(eq.expression, exp.Column)
            and str(eq.this.table).lower() != str(eq.expression.table).lower()
            for eq in on.find_all(exp.EQ)
        ):
            raise SqlRejected("JOIN must equate columns of the joined datasets")

    select_aliases = {str(a.alias).lower() for a in tree.expressions if isinstance(a, exp.Alias)}
    visible = {c for ds in datasets for c in allowed[ds]}
    for col in tree.find_all(exp.Column):
        name = str(col.name).lower()
        if isinstance(col.this, exp.Star):
            continue
        qual = str(col.table).lower()
        if qual:
            ds = alias_to_ds.get(qual)
            if ds is None or name not in allowed[ds]:
                raise SqlRejected("column not available")
        elif name not in visible and name not in select_aliases:
            raise SqlRejected("column not available")

    limit = max_rows
    lim = tree.args.get("limit")
    if lim is not None:
        try:
            limit = min(int(lim.expression.name), max_rows)
        except (AttributeError, ValueError) as e:
            raise SqlRejected("LIMIT must be a number") from e
    tree = tree.limit(limit + 1)  # one extra row detects truncation
    return ValidatedQuery(tree.sql(dialect="sqlite"), tuple(dict.fromkeys(datasets)), limit)
