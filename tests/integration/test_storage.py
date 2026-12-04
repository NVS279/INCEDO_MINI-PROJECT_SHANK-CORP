from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from shank_assistant.core.config import PROJECT_ROOT
from shank_assistant.core.db import make_engine
from shank_assistant.indexing.probes import probe_qdrant_embedded, probe_sqlite_fts5

pytestmark = pytest.mark.integration


def test_sqlite_wal_and_fts5_bm25(tmp_path: Path) -> None:
    r = probe_sqlite_fts5(tmp_path / "p.db")
    assert r["journal_mode"] == "wal"
    assert set(r["fts5_hits"]) == {"d1", "d3"}  # "per diem" docs only


def test_engine_pragmas(tmp_path: Path) -> None:
    eng = make_engine(tmp_path / "e.db")
    with eng.connect() as c:
        assert c.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        assert c.execute(text("PRAGMA foreign_keys")).scalar() == 1
    eng.dispose()


def test_qdrant_embedded_filter_inside_search(tmp_path: Path) -> None:
    r = probe_qdrant_embedded(tmp_path / "q")
    assert r["filtered_hits"] == [1, 3]  # the closer 'hr' vector (id 2) is excluded by filter


def test_alembic_upgrade_and_downgrade(tmp_path: Path) -> None:
    db = tmp_path / "m.db"
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "src/shank_assistant/migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db.as_posix()}")
    command.upgrade(cfg, "head")
    eng = make_engine(db)
    assert "app_meta" in inspect(eng).get_table_names()
    eng.dispose()
    command.downgrade(cfg, "base")
    eng = make_engine(db)
    assert "app_meta" not in inspect(eng).get_table_names()
    eng.dispose()


def test_local_qdrant_closes_cleanly_and_releases_files(tmp_path: Path) -> None:
    """Regression: no unclosed-SQLite ResourceWarning; files deletable after close (Windows)."""
    import gc
    import shutil
    import warnings

    from qdrant_client import models
    from qdrant_client.local.persistence import CollectionPersistence

    from shank_assistant.indexing.qdrant_local import open_local_qdrant

    CollectionPersistence.CHECK_SAME_THREAD = None  # force the first-use path again
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ResourceWarning)
        client = open_local_qdrant(tmp_path / "q")
        client.create_collection(
            "c", vectors_config=models.VectorParams(size=2, distance=models.Distance.DOT)
        )
        client.upsert("c", points=[models.PointStruct(id=1, vector=[1.0, 0.0])])
        client.close()
        gc.collect()
    assert [w for w in caught if issubclass(w.category, ResourceWarning)] == []
    shutil.rmtree(tmp_path / "q")  # raises on Windows if any file handle were still open
    assert not (tmp_path / "q").exists()
