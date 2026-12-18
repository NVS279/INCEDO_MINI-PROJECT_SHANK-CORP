"""Low-confidence OCR numeric tokens per published scan (P8 data; P9: kept current on upload).

Re-runs the SAME Tesseract call and render DPI used at ingestion and stores the numeric tokens
read below `threshold`. Verification (`generation/ocr_confidence.py`) refuses a claim whose cited
number is one of them. P9 gap fix: the API's reindex hook calls `refresh()` so a newly published
or replaced scan gets its entry without the manual script; only missing/stale scans are re-OCRed.
Tesseract runs inside the heavy-model admission lock like ingestion OCR.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from shank_assistant.core.resources import HeavyModelLock
from shank_assistant.indexing.catalog import Catalog
from shank_assistant.ingestion.parsers import ocr as ocr_mod

DIGIT = re.compile(r"\d")


def low_conf_tokens(path: Path, dpi: int, threshold: float) -> tuple[list[list[object]], int, int]:
    """([[text, conf, page]], pages, numeric tokens) for one scanned PDF."""
    import pypdfium2 as pdfium  # local import: only OCR refresh renders pages

    pages = len(pdfium.PdfDocument(str(path)))
    low: list[list[object]] = []
    numeric = 0
    for p in range(pages):
        image = ocr_mod._render(path, p, dpi)
        for _key, box in ocr_mod._tesseract_words(image):
            text, conf = box[4], box[5]
            if not DIGIT.search(text):
                continue
            numeric += 1
            if conf < threshold:
                low.append([text, round(conf, 3), p + 1])
    return low, pages, numeric


def refresh(
    catalog: Catalog,
    root: Path,
    dest: Path,
    dpi: int,
    lock: HeavyModelLock | None = None,
    est_ram_gb: float = 0.6,
    threshold: float = 0.80,
    force: bool = False,
) -> dict[str, Any]:
    """Add/replace entries for published scans that are missing or whose sha256 changed; drop
    entries of documents no longer published. Returns counts (no content)."""
    data: dict[str, dict[str, object]] = {}
    if dest.is_file() and not force:
        data = json.loads(dest.read_text(encoding="utf-8"))
    scans = {d.doc_id: d for d in catalog.list_documents()
             if d.format == "scan" and d.lifecycle == "published"}  # fmt: skip
    stats = {"scans": len(scans), "updated": 0, "removed": 0, "low": 0}
    for doc_id in [k for k in data if k not in scans]:
        del data[doc_id]
        stats["removed"] += 1
    for doc_id, d in scans.items():
        if data.get(doc_id, {}).get("sha256") == d.sha256:
            continue
        path = root / d.file_relpath
        if lock is not None:
            with lock.admit("tesseract", est_ram_gb):
                low, _pages, _n = low_conf_tokens(path, dpi, threshold)
        else:
            low, _pages, _n = low_conf_tokens(path, dpi, threshold)
        data[doc_id] = {"sha256": d.sha256, "threshold": threshold, "tokens": low}
        stats["updated"] += 1
        stats["low"] += len(low)
    if stats["updated"] or stats["removed"] or not dest.is_file():
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(data, indent=1), encoding="utf-8")
    return stats
