"""Remove rebuildable index artifacts (dry run unless --apply). Stop the app/experiments first.

  * production Qdrant: keep the ACTIVE collection plus the most recent previous one (instant
    rollback target); older collections are unreferenced and removed;
  * production BM25 (SQLite FTS5) tables: same rule, keyed by index revision;
  * --workspaces: also remove experiment workspaces (var/experiments/ws/*). They are caches -
    `run_experiment.py` rebuilds one in seconds from the shared embedding cache.
Experiment results in docs/experiments/ are never touched.

Usage: python scripts/cleanup.py [--apply] [--workspaces] [--keep-previous N]
"""

from __future__ import annotations

import argparse

from shank_assistant.app.container import open_app
from shank_assistant.evaluation.workspace import cleanup_workspaces
from shank_assistant.indexing.fts import drop_fts_except
from shank_assistant.indexing.index_build import get_active
from shank_assistant.indexing.qdrant_local import local_collections, prune_collections


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="delete (default: dry run)")
    ap.add_argument("--workspaces", action="store_true", help="also remove experiment workspaces")
    ap.add_argument("--keep-previous", type=int, default=1)
    ns = ap.parse_args()
    verb = "removed" if ns.apply else "would remove"
    app = open_app()
    try:
        active = get_active(app.catalog)
        data_path, qdrant_path = app.settings.data_path, app.settings.qdrant_path
        if active is None:
            print("no active index; nothing pruned")
            return 1
        older = [c for c in local_collections(qdrant_path) if c != active.collection]
        keep = {active.collection, *older[len(older) - ns.keep_previous :]}
        revs = {c.removeprefix("chunks_") for c in keep}
        print(f"{verb} BM25 tables:", drop_fts_except(app.engine, revs, dry_run=not ns.apply))
    finally:
        app.close()  # no client may hold the store while directories are removed
    print(f"active {active.collection}; keep {sorted(keep)}")
    print(f"{verb} collections:", prune_collections(qdrant_path, keep, dry_run=not ns.apply))
    if ns.workspaces:
        print(f"{verb} workspaces:", cleanup_workspaces(data_path, set(), dry_run=not ns.apply))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
