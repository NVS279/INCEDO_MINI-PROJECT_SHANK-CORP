"""Execute one validated SELECT inside a per-request, authorization-scoped SQLite sandbox.

Independent controls (any one failing denies the query):
  1. validator.validate_sql — AST allowlist against the user's authorized datasets/columns.
  2. Materialized scope — trusted code copies ONLY the user's authorized rows and columns of each
     referenced dataset (auth/data_access.resolve_scope) into a TEMP table of the same name, using
     bound parameters. The user query can only see those temp tables.
  3. SQLite authorizer — after materialization, every action except SELECT, READ of those temp
     tables and allowlisted functions is DENIED (main.t_* base tables, PRAGMA, ATTACH, writes, DDL).
  4. Read-only URI connection + PRAGMA query_only, progress-handler deadline, forced LIMIT.
The connection is per request and closed afterwards, so temp tables never outlive the request.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from shank_assistant.auth.data_access import DATASETS, DataScope, RowKind, authorized_datasets
from shank_assistant.auth.identity import Directory, UserContext
from shank_assistant.core.config import SqlConfig
from shank_assistant.core.errors import AccessDenied, ShankError
from shank_assistant.sql.store import read_snapshot
from shank_assistant.sql.validator import SQLITE_FUNCTIONS, SqlRejected, validate_sql

CLASS_ORDER = {"public": 0, "internal": 1, "confidential": 2, "restricted": 3}


class SqlTimeout(ShankError):
    """Query exceeded the execution budget."""


@dataclass(frozen=True)
class SqlResult:
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    truncated: bool
    sql: str
    params: tuple[Any, ...]
    datasets: tuple[str, ...]
    scopes: tuple[tuple[str, str], ...]  # (dataset, basis) — no row values
    snapshot_id: str
    classification: str
    elapsed_ms: float

    @property
    def result_hash(self) -> str:
        blob = json.dumps([self.columns, self.rows], default=str, separators=(",", ":"))
        return hashlib.sha256(blob.encode()).hexdigest()[:16]


class SqlSandbox:
    def __init__(self, db_path: Path, directory: Directory, cfg: SqlConfig) -> None:
        self.db_path = db_path
        self.directory = directory
        self.cfg = cfg

    def snapshot(self) -> str:
        return read_snapshot(self.db_path)

    def scopes(self, user: UserContext) -> dict[str, DataScope]:
        return authorized_datasets(user, self.directory)

    def execute(
        self,
        user: UserContext,
        sql: str,
        params: Sequence[Any] = (),
        *,
        trusted_template: bool = False,
    ) -> SqlResult:
        if not self.db_path.exists():
            raise ShankError("business database not built (run `tasks.py business-db`)")
        scopes = self.scopes(user)
        q = validate_sql(
            sql,
            {n: s.columns for n, s in scopes.items()},
            max_rows=self.cfg.max_rows,
            max_joins=self.cfg.max_joins,
            max_chars=self.cfg.max_sql_chars,
            allow_placeholders=trusted_template,
        )
        if any(n not in scopes for n in q.datasets):  # defence in depth (validator did this)
            raise AccessDenied("dataset not available")
        start = time.perf_counter()
        con = sqlite3.connect(f"file:{self.db_path.as_posix()}?mode=ro", uri=True)
        try:
            snap = str(con.execute("SELECT value FROM meta WHERE key='snapshot_id'").fetchone()[0])
            for ds in q.datasets:
                _materialize(con, scopes[ds])
            con.execute("PRAGMA query_only = 1")
            con.set_authorizer(_authorizer(frozenset(q.datasets)))
            deadline = time.perf_counter() + self.cfg.timeout_ms / 1000
            con.set_progress_handler(lambda: int(time.perf_counter() > deadline), 2000)
            try:
                cur = con.execute(q.sql, tuple(params))
                rows = cur.fetchmany(q.limit + 1)
            except sqlite3.OperationalError as e:
                if "interrupted" in str(e):
                    raise SqlTimeout("query exceeded the time limit") from e
                if "not authorized" in str(e) or "prohibited" in str(e):
                    raise SqlRejected("query touched a non-authorized object") from e
                raise SqlRejected("query failed") from e
            except sqlite3.DatabaseError as e:
                if "not authorized" in str(e):
                    raise SqlRejected("query touched a non-authorized object") from e
                raise SqlRejected("query failed") from e
            cols = tuple(d[0] for d in cur.description or ())
        finally:
            con.close()
        truncated = len(rows) > q.limit
        cls = max((DATASETS[d].classification for d in q.datasets), key=CLASS_ORDER.__getitem__)
        return SqlResult(
            columns=cols,
            rows=tuple(tuple(r) for r in rows[: q.limit]),
            truncated=truncated,
            sql=q.sql,
            params=tuple(params),
            datasets=q.datasets,
            scopes=tuple((d, scopes[d].basis) for d in q.datasets),
            snapshot_id=snap,
            classification=cls,
            elapsed_ms=round((time.perf_counter() - start) * 1000, 1),
        )


def _materialize(con: sqlite3.Connection, scope: DataScope) -> None:
    """Copy authorized rows/columns of one dataset into temp.<dataset> (trusted, parameterized)."""
    d = DATASETS[scope.dataset]
    cols = ", ".join(f'"{c}"' for c in scope.columns)
    base = f'SELECT {cols} FROM main."t_{d.name}"'
    if scope.kind is RowKind.ALL:
        con.execute(f'CREATE TEMP TABLE "{d.name}" AS {base}')
        return
    column = d.subject_column if scope.kind is RowKind.EMPLOYEES else d.department_column
    if column is None or scope.kind is RowKind.NONE:
        raise AccessDenied("dataset not available")
    con.execute('CREATE TEMP TABLE "_scope" (v TEXT PRIMARY KEY)')
    con.executemany('INSERT INTO temp."_scope" VALUES (?)', [(v,) for v in sorted(scope.values)])
    con.execute(
        f'CREATE TEMP TABLE "{d.name}" AS {base} WHERE "{column}" IN (SELECT v FROM temp."_scope")'
    )
    con.execute('DROP TABLE temp."_scope"')


def _authorizer(datasets: frozenset[str]) -> Any:
    ok, deny = sqlite3.SQLITE_OK, sqlite3.SQLITE_DENY

    def check(action: int, a1: str | None, a2: str | None, db: str | None, _src: str | None) -> int:
        if action == sqlite3.SQLITE_SELECT:
            return ok
        if action == sqlite3.SQLITE_READ:
            # Table-only reads (COUNT(*)) report db=None. Dataset names never exist in `main`
            # (base tables are t_*), so a dataset name can only resolve to its temp table.
            return ok if db in ("temp", None) and (a1 or "").lower() in datasets else deny
        if action == sqlite3.SQLITE_FUNCTION:
            return ok if (a2 or "").lower() in SQLITE_FUNCTIONS else deny
        return deny

    return check
