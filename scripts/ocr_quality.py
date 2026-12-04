"""Measure OCR quality of the corpus scans against generator ground truth, per engine.

Usage: python scripts/ocr_quality.py
Both engines read the same pages rendered at the configured DPI, through the same line grouping
used by ingestion. Writes docs/experiments/ocr_quality.json (metrics only, no document text).
"""

from __future__ import annotations

import json
import time

import pypdfium2 as pdfium

from shank_assistant.app.container import open_app
from shank_assistant.core.config import PROJECT_ROOT
from shank_assistant.corpus.build import source_elements
from shank_assistant.corpus.markup import plain_lines
from shank_assistant.corpus.writers import BANNER
from shank_assistant.evaluation.ocr_quality import glued_pairs, tesseract_available, wer, words
from shank_assistant.ingestion.parsers import ocr


def main() -> int:
    app = open_app()
    try:
        ing = app.settings.ingestion
        ocr.configure(
            ocr.resolve_rec_model(
                ing.ocr_rec_repo,
                ing.ocr_rec_revision,
                ing.ocr_rec_file,
                app.settings.data_path / ing.ocr_cache_dir,
            )
        )
        engines = ["rapidocr"] + (["tesseract"] if tesseract_available() else [])
        scans = [d for d in app.catalog.list_documents() if d.format == "scan"]
        results = []
        for d in sorted(scans, key=lambda x: x.doc_id):
            truth = "\n".join([f"{d.doc_id} | {BANNER}", *plain_lines(source_elements(d.doc_id))])
            path = PROJECT_ROOT / d.file_relpath
            row: dict[str, object] = {"doc_id": d.doc_id, "ref_words": len(words(truth))}
            for eng in engines:
                t0 = time.perf_counter()
                lines, confs = [], []
                for i in range(len(pdfium.PdfDocument(str(path)))):
                    blocks, conf = ocr.ocr_pdf_page(path, i, ing.ocr_dpi, eng)
                    lines += [b.text for b in blocks]
                    confs.append(conf)
                text = "\n".join(lines)
                row[f"{eng}_wer"] = round(wer(truth, text), 4)
                row[f"{eng}_glued"] = glued_pairs(truth, text)
                row[f"{eng}_conf"] = round(sum(confs) / len(confs), 3)
                row[f"{eng}_seconds"] = round(time.perf_counter() - t0, 1)
            ocr.release_engine()
            results.append(row)
            print(row)
        out = PROJECT_ROOT / "docs" / "experiments" / "ocr_quality.json"
        out.write_text(
            json.dumps(
                {"dpi": ing.ocr_dpi, "logic": ocr.OCR_LOGIC_VERSION, "scans": results}, indent=1
            ),
            encoding="utf-8",
        )
        return 0
    finally:
        app.close()


if __name__ == "__main__":
    raise SystemExit(main())
