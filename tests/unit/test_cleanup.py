"""Index lifecycle cleanup: dry run changes nothing; apply removes only unkept collections."""

from __future__ import annotations

import json
from pathlib import Path

from shank_assistant.evaluation.workspace import cleanup_workspaces
from shank_assistant.indexing.qdrant_local import local_collections, prune_collections


def _layout(root: Path, names: list[str]) -> None:
    (root / "collection").mkdir(parents=True)
    for n in names:
        (root / "collection" / n).mkdir()
        (root / "collection" / n / "storage.sqlite").write_text("x")
    meta = {"collections": {n: {} for n in names}, "aliases": {}}
    (root / "meta.json").write_text(json.dumps(meta))


def test_prune_keeps_active_and_previous(tmp_path: Path) -> None:
    _layout(tmp_path, ["c1", "c2", "c3", "c4"])
    assert prune_collections(tmp_path, {"c4", "c3"}) == ["c1", "c2"]  # dry run
    assert local_collections(tmp_path) == ["c1", "c2", "c3", "c4"]
    assert prune_collections(tmp_path, {"c4", "c3"}, dry_run=False) == ["c1", "c2"]
    assert local_collections(tmp_path) == ["c3", "c4"]
    assert sorted(p.name for p in (tmp_path / "collection").iterdir()) == ["c3", "c4"]


def test_workspace_cleanup_respects_keep(tmp_path: Path) -> None:
    ws = tmp_path / "experiments" / "ws"
    for k in ("a", "b"):
        (ws / k).mkdir(parents=True)
    assert cleanup_workspaces(tmp_path, {"a"}, dry_run=False) == ["b"]
    assert [p.name for p in ws.iterdir()] == ["a"]
