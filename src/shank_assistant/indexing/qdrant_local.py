"""Opening embedded (local-mode) Qdrant safely on Windows / Python 3.13.

Two qdrant-client 1.20.0 local-mode issues were found in Phase 0 (see docs/BACKLOG.md):

1. `CollectionPersistence.__init__` probes SQLite thread-safety inside
   `with sqlite3.connect(":memory:")`. A `with` block on a sqlite3 connection commits but does
   NOT close it, so Python 3.13 emits `ResourceWarning: unclosed database`. We pre-compute the
   same class flag with a connection we do close, so the library skips its probe.
   Remove this when upstream closes the connection.
2. `delete_collection()` drops the collection without closing its SQLite file, so on Windows the
   following `rmtree(..., ignore_errors=True)` silently leaves files behind. Therefore: never
   delete-in-place in local mode; build a NEW collection name and switch to it (Phase 1 index
   activation), and remove old directories only after `client.close()`.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any


def _init_thread_safety_flag() -> None:
    from qdrant_client.local.persistence import CollectionPersistence

    if getattr(CollectionPersistence, "CHECK_SAME_THREAD", False) is not None:
        return  # already initialised (or attribute removed upstream): nothing to do
    with closing(sqlite3.connect(":memory:")) as conn:
        row = conn.execute(
            "select * from pragma_compile_options where compile_options like 'THREADSAFE=%'"
        ).fetchone()
    # Same rule as the library: only THREADSAFE=1 (serialized) allows cross-thread use.
    CollectionPersistence.CHECK_SAME_THREAD = row[0] != "THREADSAFE=1"


def open_local_qdrant(path: Path) -> Any:
    """Return a local-mode QdrantClient (single owner process; close it when done)."""
    from qdrant_client import QdrantClient

    _init_thread_safety_flag()
    return QdrantClient(path=str(path))


def local_collections(path: Path) -> list[str]:
    """Collection names in creation order (meta.json keeps insertion order)."""
    meta = path / "meta.json"
    if not meta.is_file():
        return []
    return list(json.loads(meta.read_text(encoding="utf-8")).get("collections", {}))


def prune_collections(path: Path, keep: set[str], dry_run: bool = True) -> list[str]:
    """Remove local collections not in `keep`: drop them from meta.json (atomic rewrite), then
    delete their directories. Run only with NO client open on `path` (issue 2 above); the caller
    is a standalone maintenance command, never the serving process."""
    meta = path / "meta.json"
    if not meta.is_file():
        return []
    data = json.loads(meta.read_text(encoding="utf-8"))
    drop = [c for c in data.get("collections", {}) if c not in keep]
    if dry_run or not drop:
        return drop
    for c in drop:
        data["collections"].pop(c)
        data.get("aliases", {}).pop(c, None)
    tmp = meta.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, meta)
    for c in drop:
        shutil.rmtree(path / "collection" / c)  # raises if a file is still locked: fail loudly
    return drop
