"""OCR for image-only PDF pages: pypdfium2 renders the page, RapidOCR (PP-OCRv4 ONNX, Apache-2.0)
reads it. Runs only during ingestion, inside the heavy-model admission lock, never at query time.

Output: one `ocr_line` block per visual line, with bbox converted to PDF points and the mean
recognition confidence, so citations can point at the scanned line. Boxes on the same line
separated by a wide gap (table columns) are joined with " | ". We never invent text: if the OCR
confidence is low the whole document is quarantined by the pipeline.
"""

from __future__ import annotations

import itertools
import re
from pathlib import Path
from typing import Any

from shank_assistant.ingestion.models import Block

NUMBERED_HEADING = re.compile(r"^\d{1,2}\.\s*[A-Z][^.]{2,70}$")
_ENGINE: Any = None
_REC_MODEL: Path | None = None


def configure(rec_model: Path | None) -> None:
    """Select the recognition model (resolved offline by the pipeline); None = bundled model."""
    global _REC_MODEL, _ENGINE
    if rec_model != _REC_MODEL:
        _REC_MODEL, _ENGINE = rec_model, None


def resolve_rec_model(repo: str, revision: str, filename: str, cache_dir: Path) -> Path:
    """Find the pinned recogniser in the local cache. Never downloads (offline runtime)."""
    from huggingface_hub import hf_hub_download

    return Path(
        hf_hub_download(
            repo, filename, revision=revision, cache_dir=str(cache_dir), local_files_only=True
        )
    )


def _engine() -> Any:
    global _ENGINE
    if _ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR

        _ENGINE = RapidOCR(rec_model_path=str(_REC_MODEL)) if _REC_MODEL else RapidOCR()
    return _ENGINE


def release_engine() -> None:
    """Drop the ONNX sessions so their memory is returned before the next heavy stage."""
    global _ENGINE
    _ENGINE = None


def ocr_pdf_page(path: Path, page_index: int, dpi: int = 200) -> tuple[list[Block], float]:
    import numpy as np
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(path))
    try:
        page = pdf[page_index]
        scale = dpi / 72.0
        image = page.render(scale=scale, grayscale=True).to_pil()
        page.close()
    finally:
        pdf.close()
    result, _ = _engine()(np.asarray(image.convert("RGB")))
    if not result:
        return [], 0.0
    boxes = []
    for quad, text, conf in result:
        xs = [p[0] for p in quad]
        ys = [p[1] for p in quad]
        boxes.append((min(xs), min(ys), max(xs), max(ys), str(text), float(conf)))
    boxes.sort(key=lambda b: ((b[1] + b[3]) / 2, b[0]))
    lines: list[list[tuple[float, float, float, float, str, float]]] = []
    for b in boxes:
        mid = (b[1] + b[3]) / 2
        if lines:
            last = lines[-1]
            last_mid = sum((x[1] + x[3]) / 2 for x in last) / len(last)
            if abs(mid - last_mid) < (b[3] - b[1]) * 0.6:
                last.append(b)
                continue
        lines.append([b])
    blocks: list[Block] = []
    confs: list[float] = []
    for i, ln in enumerate(lines):
        ln.sort(key=lambda b: b[0])
        parts = [ln[0][4]]
        for prev, cur in itertools.pairwise(ln):
            parts.append((" | " if cur[0] - prev[2] > 40 else " ") + cur[4])
        text = "".join(parts).strip()
        conf = sum(b[5] for b in ln) / len(ln)
        confs.extend(b[5] for b in ln)
        bbox = [
            round(min(b[0] for b in ln) / scale, 1),
            round(min(b[1] for b in ln) / scale, 1),
            round(max(b[2] for b in ln) / scale, 1),
            round(max(b[3] for b in ln) / scale, 1),
        ]
        loc: dict[str, Any] = {"page": page_index + 1, "bbox": bbox, "ocr_conf": round(conf, 3)}
        if page_index == 0 and i <= 2 and text.isupper() and len(text) > 8 and "|" not in text:
            blocks.append(Block("heading", text.title(), (), {**loc, "level": 1}))
        elif NUMBERED_HEADING.match(text):
            blocks.append(Block("heading", text, (), {**loc, "level": 2}))
        else:
            blocks.append(Block("ocr_line", text, (), loc))
    return blocks, (sum(confs) / len(confs) if confs else 0.0)
