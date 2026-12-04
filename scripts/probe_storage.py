"""Run SQLite WAL/FTS5 + embedded Qdrant + Alembic smoke probes in a throwaway directory."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from alembic import command
from alembic.config import Config

from shank_assistant.indexing.probes import probe_qdrant_embedded, probe_sqlite_fts5

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="shank_probe_") as tmp:
        t = Path(tmp)
        out = {
            "sqlite": probe_sqlite_fts5(t / "probe.db"),
            "qdrant": probe_qdrant_embedded(t / "qdrant"),
        }
        cfg = Config(str(ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(ROOT / "src/shank_assistant/migrations"))
        cfg.set_main_option("sqlalchemy.url", f"sqlite:///{(t / 'mig.db').as_posix()}")
        command.upgrade(cfg, "head")
        command.downgrade(cfg, "base")
        out["alembic"] = "upgrade head + downgrade base OK"
    print(json.dumps(out, indent=2))
    ok = out["sqlite"]["journal_mode"] == "wal" and out["qdrant"]["filtered_hits"][0] == 1
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
