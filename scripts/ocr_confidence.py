"""Per-word OCR confidence for published scans (Phase 8, bounded OCR fix; no re-indexing).

Re-runs the SAME Tesseract call and render DPI used at ingestion on every published document with
format "scan", and stores the numeric tokens Tesseract read with low confidence. Verification then
refuses a claim whose cited number is one of these tokens on the cited line
(`generation/ocr_confidence.py`). High confidence is NOT treated as proof: those numbers still go
through every normal check.

Output `var/ocr_lowconf.json` (git-ignored, regenerable): {doc_id: {"sha256", "tokens": [[text,
conf, page]]}}. A document whose sha256 changed is ignored at query time until this is re-run.

    python scripts/ocr_confidence.py [--threshold 0.80]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time

from shank_assistant.app.container import open_app
from shank_assistant.core.config import PROJECT_ROOT
from shank_assistant.ingestion.parsers import ocr as ocr_mod

DIGIT = re.compile(r"\d")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--threshold", type=float, default=0.80)
    a = ap.parse_args()
    app = open_app()
    dpi = app.settings.ingestion.ocr_dpi
    import pypdfium2 as pdfium  # local import: only this script renders pages

    out: dict[str, dict[str, object]] = {}
    stats = {"docs": 0, "pages": 0, "numeric_tokens": 0, "low": 0}
    t0 = time.perf_counter()
    for d in app.catalog.list_documents():
        if d.format != "scan" or d.lifecycle != "published":
            continue
        path = PROJECT_ROOT / d.file_relpath
        pages = len(pdfium.PdfDocument(str(path)))
        low: list[list[object]] = []
        for p in range(pages):
            image = ocr_mod._render(path, p, dpi)
            for _key, box in ocr_mod._tesseract_words(image):
                text, conf = box[4], box[5]
                if not DIGIT.search(text):
                    continue
                stats["numeric_tokens"] += 1
                if conf < a.threshold:
                    low.append([text, round(conf, 3), p + 1])
            stats["pages"] += 1
        stats["docs"] += 1
        stats["low"] += len(low)
        out[d.doc_id] = {"sha256": d.sha256, "threshold": a.threshold, "tokens": low}
        print(f"{d.doc_id}: {pages} pages, {len(low)} low-confidence numeric tokens", flush=True)
    dest = app.settings.data_path / "ocr_lowconf.json"
    dest.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({**stats, "seconds": round(time.perf_counter() - t0, 1)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
