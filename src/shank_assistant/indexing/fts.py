"""SQLite FTS5 table per index revision (built with the Qdrant collection, ADR 0014).

`fts_<revision>` holds (chunk_id, doc_id, body) for every published chunk of that revision; body =
the same contextual input as the embedding (title > section, then text). Searching it, with the
access filter inside the SQL, is retrieval/sparse.py's job.
"""

from __future__ import annotations

import re

import sqlalchemy as sa
from sqlalchemy import Engine

from shank_assistant.indexing.catalog import ChunkRecord, DocumentRecord

_REV = re.compile(r"^[0-9a-f]{6,64}$")
_SHADOW = ("_data", "_idx", "_content", "_docsize", "_config")
TOKENIZER = "porter unicode61 remove_diacritics 2"


def table_name(revision: str) -> str:
    if not _REV.match(revision):
        raise ValueError("invalid index revision")  # identifiers are never user-controlled
    return f"fts_{revision}"


def fts_input(doc: DocumentRecord, chunk: ChunkRecord) -> str:
    """Same contextual input as the embedding (title > section, then the chunk text)."""
    section = chunk.section_path.split(" > ")[1:] if chunk.section_path else []
    return " > ".join([doc.title, *section]) + "\n" + chunk.text


def build_fts(
    engine: Engine, revision: str, items: list[tuple[DocumentRecord, ChunkRecord]]
) -> int:
    """(Re)create the FTS table of `revision` from published chunks; returns the row count."""
    name = table_name(revision)
    with engine.begin() as conn:
        conn.exec_driver_sql(f"DROP TABLE IF EXISTS {name}")
        conn.exec_driver_sql(
            f"CREATE VIRTUAL TABLE {name} USING fts5("
            f"chunk_id UNINDEXED, doc_id UNINDEXED, body, tokenize='{TOKENIZER}')"
        )
        if items:
            conn.execute(
                sa.text(f"INSERT INTO {name} (chunk_id, doc_id, body) VALUES (:c, :d, :b)"),  # noqa: S608 - validated revision id
                [{"c": c.chunk_id, "d": d.doc_id, "b": fts_input(d, c)} for d, c in items],
            )
        return int(conn.exec_driver_sql(f"SELECT count(*) FROM {name}").scalar_one())  # noqa: S608


def fts_count(engine: Engine, revision: str) -> int | None:
    name = table_name(revision)
    with engine.connect() as conn:
        exists = conn.execute(
            sa.text("SELECT 1 FROM sqlite_master WHERE type='table' AND name=:n"), {"n": name}
        ).first()
        if exists is None:
            return None
        return int(conn.exec_driver_sql(f"SELECT count(*) FROM {name}").scalar_one())  # noqa: S608


def list_fts(engine: Engine) -> list[str]:
    """Revisions that have an FTS table (FTS5 shadow tables excluded)."""
    with engine.connect() as conn:
        names = [
            str(r[0])
            for r in conn.execute(
                sa.text("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'fts%'")
            )
        ]
    return [n[4:] for n in names if n.startswith("fts_") and not n.endswith(_SHADOW)]


def drop_fts_except(engine: Engine, keep: set[str], dry_run: bool = False) -> list[str]:
    """Remove FTS tables of revisions no longer referenced (cleanup task)."""
    dropped = [rev for rev in list_fts(engine) if rev not in keep]
    if dry_run:
        return dropped
    with engine.begin() as conn:
        for rev in dropped:
            conn.exec_driver_sql(f"DROP TABLE IF EXISTS {table_name(rev)}")
    return dropped
