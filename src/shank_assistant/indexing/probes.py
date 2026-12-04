"""Storage smoke probes used by `tasks.py probe-storage` and integration tests.

They prove the local storage stack works on THIS machine: SQLite in WAL mode, FTS5 BM25
ranking, and embedded (serverless) Qdrant create/upsert/filtered search/delete.
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any


def probe_sqlite_fts5(db_path: Path) -> dict[str, Any]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    con = sqlite3.connect(db_path)
    try:
        mode = con.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        con.execute("DROP TABLE IF EXISTS probe_fts")
        con.execute("CREATE VIRTUAL TABLE probe_fts USING fts5(doc_id UNINDEXED, body)")
        rows = [
            ("d1", "Travel per diem for L3 managers is revised for FY2026"),
            ("d2", "Laptop encryption is mandatory for all employees"),
            ("d3", "Per diem claims need receipts above the threshold"),
        ]
        con.executemany("INSERT INTO probe_fts VALUES (?, ?)", rows)
        hits = con.execute(
            "SELECT doc_id, bm25(probe_fts) FROM probe_fts WHERE probe_fts MATCH ? "
            "ORDER BY bm25(probe_fts)",
            ("per diem",),
        ).fetchall()
        con.execute("DROP TABLE probe_fts")
        con.commit()
    finally:
        con.close()
    return {
        "sqlite_version": sqlite3.sqlite_version,
        "journal_mode": mode,
        "fts5_hits": [h[0] for h in hits],
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
    }


def probe_qdrant_embedded(path: Path) -> dict[str, Any]:
    from qdrant_client import models

    from shank_assistant.indexing.qdrant_local import open_local_qdrant

    t0 = time.perf_counter()
    client = open_local_qdrant(path)
    name = "probe"
    try:
        # Expects a fresh path; no delete_collection in local mode (leaks files on Windows,
        # see indexing/qdrant_local.py). The caller removes the directory after close().
        client.create_collection(
            name, vectors_config=models.VectorParams(size=4, distance=models.Distance.COSINE)
        )
        client.upsert(
            name,
            points=[
                models.PointStruct(id=1, vector=[1, 0, 0, 0], payload={"dept": "finance"}),
                models.PointStruct(id=2, vector=[0.9, 0.1, 0, 0], payload={"dept": "hr"}),
                models.PointStruct(id=3, vector=[0, 1, 0, 0], payload={"dept": "finance"}),
            ],
        )
        # Access filter applied INSIDE the vector search (not after) - the pattern used for ACLs.
        flt = models.Filter(
            must=[models.FieldCondition(key="dept", match=models.MatchValue(value="finance"))]
        )
        res = client.query_points(
            name, query=[1.0, 0.0, 0.0, 0.0], query_filter=flt, limit=2
        ).points
    finally:
        client.close()
    return {
        "filtered_hits": [p.id for p in res],
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
    }
