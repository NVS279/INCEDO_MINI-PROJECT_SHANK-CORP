"""Authorized seed import of data/metadata.csv + index build. Thin CLI over ingestion.pipeline.

Usage: python scripts/ingest.py [--only DOC-001,DOC-002]
Each item is submitted by its department's documented uploader (an L3 manager, never the head)
and approved by the head(s) of the owner and co-owner departments: the same checks a future
upload API will run. Writes var/reports/ingestion_<revision>.json.
"""

from __future__ import annotations

import argparse
import csv
import time

from shank_assistant.app.container import open_app
from shank_assistant.core.config import PROJECT_ROOT
from shank_assistant.core.request_context import request_scope
from shank_assistant.core.resources import take_snapshot
from shank_assistant.indexing.index_build import build_and_activate
from shank_assistant.ingestion.pipeline import Ingestor, default_uploader, write_report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="", help="comma-separated doc IDs")
    ns = ap.parse_args()
    only = {x.strip() for x in ns.only.split(",") if x.strip()}
    app = open_app()
    try:
        with open(PROJECT_ROOT / "data" / "metadata.csv", encoding="utf-8", newline="") as fh:
            rows = [r for r in csv.DictReader(fh) if not only or r["doc_id"] in only]
        ing = Ingestor(app.settings, app.catalog, app.audit, app.directory, embedder=app.embedder)
        results = []
        t0 = time.perf_counter()
        with request_scope():
            for meta in rows:
                uploader = app.directory.resolve(default_uploader(app.directory, meta["owner"]))
                r = ing.ingest_item(uploader, meta)
                results.append(r)
                print(
                    f"{r.doc_id:8} {r.status:14} chunks={r.chunks:3} {r.seconds:5.1f}s {r.reason}"
                )
            t_ingest = time.perf_counter() - t0
            t1 = time.perf_counter()
            active, built = build_and_activate(
                app.catalog,
                app.embedder,
                app.settings.qdrant_path,
                contextual=app.settings.embedding.contextual_prefix,
            )
            t_index = time.perf_counter() - t1
            app.audit.record(
                "svc-ingestion-worker",
                "index_activate",
                "built" if built else "unchanged",
                active.collection,
                {"chunks": active.chunks, "embedder": active.embedder},
            )
        snap = take_snapshot(PROJECT_ROOT)
        report = app.settings.data_path / "reports" / f"ingestion_{active.revision}.json"
        write_report(
            results,
            report,
            {
                "index": active.__dict__,
                "index_built": built,
                "ingest_seconds": round(t_ingest, 2),
                "index_seconds": round(t_index, 2),
                "process_rss_gb": snap.process_rss_gb,
                "ram_available_gb": snap.ram_available_gb,
            },
        )
        ok, n = app.audit.verify_chain()
        print(
            f"index {active.collection}: {active.chunks} chunks "
            f"({'built' if built else 'unchanged'}) "
            f"| ingest {t_ingest:.1f}s index {t_index:.1f}s | RSS {snap.process_rss_gb} GB "
            f"| audit chain {'OK' if ok else 'BROKEN'} ({n} events) | report {report.name}"
        )
        return 0 if ok else 1
    finally:
        app.close()


if __name__ == "__main__":
    raise SystemExit(main())
