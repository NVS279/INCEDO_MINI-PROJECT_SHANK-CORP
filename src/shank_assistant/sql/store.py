"""Build the read-only business database from the canonical tables (spec 02-D).

Base tables are stored as `t_<dataset>` and are NEVER queried directly by user/model SQL: the
sandbox copies authorized rows/columns into same-named TEMP tables per request and its SQLite
authorizer denies every read of the `main` schema. The business DB holds no auth, trace or secret
tables (those live in var/shank.db). A snapshot ID (content hash) is cited with every result.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Any

from shank_assistant.auth.data_access import MIN_GROUP
from shank_assistant.structured.business_data import Table, build_tables, records

SUMMARY_MONTH = "2026-11"


def payroll_summary(payroll: Table, min_group: int = MIN_GROUP) -> Table:
    """Department x grade aggregates for one month, with primary suppression (< min_group people)
    and complementary suppression (a department with exactly one suppressed cell also hides its
    next-smallest cell) so no hidden cell can be recovered by differencing published cells."""
    cells: dict[tuple[str, str], list[float]] = defaultdict(list)
    for r in records(payroll):
        if r["pay_month"] == SUMMARY_MONTH:
            cells[(str(r["department"]), str(r["grade"]))].append(float(r["gross_inr"]))
    by_dept: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for (dept, grade), vals in cells.items():
        by_dept[dept].append((grade, len(vals)))
    hidden: set[tuple[str, str]] = set()
    for dept, grades in by_dept.items():
        small = [g for g, n in grades if n < min_group]
        hidden.update((dept, g) for g in small)
        if len(small) == 1:
            rest = sorted((n, g) for g, n in grades if g not in small)
            if rest:
                hidden.add((dept, rest[0][1]))
    rows: list[tuple[Any, ...]] = []
    for (dept, grade), vals in sorted(cells.items()):
        if (dept, grade) in hidden:
            rows.append((dept, grade, None, None, None, "yes"))
        else:
            total = round(sum(vals), 2)
            rows.append((dept, grade, len(vals), total, round(total / len(vals), 2), "no"))
    cols = (
        ("department", "TEXT"),
        ("grade", "TEXT"),
        ("headcount", "INTEGER"),
        ("total_monthly_gross_inr", "REAL"),
        ("avg_monthly_gross_inr", "REAL"),
        ("suppressed", "TEXT"),
    )
    return Table(
        "payroll_summary",
        cols,
        rows,
        f"Payroll aggregates {SUMMARY_MONTH} (suppressed < {min_group}).",
    )


def snapshot_id(tables: dict[str, Table]) -> str:
    h = hashlib.sha256()
    for name in sorted(tables):
        h.update(name.encode())
        h.update(json.dumps(tables[name].rows, default=str).encode())
    return "BIZ-" + h.hexdigest()[:12]


def build_business_db(path: Path, gen_dir: Path) -> tuple[str, dict[str, int]]:
    """(Re)build atomically: write to a temp file, then replace. Returns (snapshot, row counts)."""
    tables = build_tables(gen_dir)
    tables["payroll_summary"] = payroll_summary(tables["payroll"])
    snap = snapshot_id(tables)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    try:
        for t in tables.values():
            cols = ", ".join(f'"{c}" {typ}' for c, typ in t.columns)
            con.execute(f'CREATE TABLE "t_{t.name}" ({cols})')
            marks = ", ".join("?" for _ in t.columns)
            con.executemany(f'INSERT INTO "t_{t.name}" VALUES ({marks})', t.rows)
        con.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        counts = {t.name: len(t.rows) for t in tables.values()}
        con.executemany(
            "INSERT INTO meta VALUES (?, ?)",
            [("snapshot_id", snap), ("as_of", "2026-11-30"), ("row_counts", json.dumps(counts))],
        )
        con.commit()
    finally:
        con.close()
    tmp.replace(path)
    return snap, counts


def read_snapshot(path: Path) -> str:
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        row = con.execute("SELECT value FROM meta WHERE key = 'snapshot_id'").fetchone()
    finally:
        con.close()
    if row is None:
        raise RuntimeError("business database has no snapshot id")
    return str(row[0])
