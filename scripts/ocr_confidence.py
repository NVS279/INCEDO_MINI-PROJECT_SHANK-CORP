"""Per-word OCR confidence for published scans (Phase 8, bounded OCR fix; no re-indexing).

Thin CLI over `shank_assistant.ingestion.ocr_lowconf` (P9: the API also refreshes this file on
every reindex, so uploads get entries automatically). Output `var/ocr_lowconf.json` (git-ignored,
regenerable): {doc_id: {"sha256", "tokens": [[text, conf, page]]}}.

    python scripts/ocr_confidence.py [--threshold 0.80] [--incremental]
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from shank_assistant.app.container import open_app
from shank_assistant.core.config import PROJECT_ROOT
from shank_assistant.ingestion.ocr_lowconf import refresh


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--threshold", type=float, default=0.80)
    ap.add_argument("--incremental", action="store_true", help="only missing/changed scans")
    a = ap.parse_args()
    app = open_app()
    s = app.settings
    t0 = time.perf_counter()
    dest = s.data_path / s.guardrails.ocr_lowconf_file
    stats = refresh(
        app.catalog, PROJECT_ROOT, dest, s.ingestion.ocr_dpi,
        threshold=a.threshold, force=not a.incremental,
    )  # fmt: skip
    print(json.dumps({**stats, "seconds": round(time.perf_counter() - t0, 1)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
