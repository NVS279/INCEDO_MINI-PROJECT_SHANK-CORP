"""OCR for image-only PDF pages: pypdfium2 renders the page; the configured engine reads it.
Engines: Tesseract 5 CLI (Apache-2.0, default since Phase 2: 2-6% WER vs 7-24% for RapidOCR on
the corpus scans, see docs/experiments/ocr_quality.json) or RapidOCR (PP-OCRv3 ONNX, Apache-2.0).
Runs only during ingestion, inside the heavy-model admission lock, never at query time.

Output: one `ocr_line` block per visual line, with bbox converted to PDF points and the mean
recognition confidence, so citations can point at the scanned line. Boxes on the same line
separated by a wide gap (table columns) are joined with " | ". We never invent text: if the OCR
confidence is low the whole document is quarantined by the pipeline.
"""

from __future__ import annotations

import itertools
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from shank_assistant.ingestion.models import Block

# Bump when line grouping / confidence / heading logic changes: it is part of the parse-cache and
# idempotence keys, so cached OCR output from older logic is never reused.
OCR_LOGIC_VERSION = "ocr-2.2"  # 2.2: Tesseract TSV decoded as UTF-8 (was locale cp1252)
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


Box = tuple[float, float, float, float, str, float]  # x0, y0, x1, y1 (pixels), text, conf 0-1


def _render(path: Path, page_index: int, dpi: int) -> Any:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(path))
    try:
        page = pdf[page_index]
        image = page.render(scale=dpi / 72.0, grayscale=True).to_pil()
        page.close()
    finally:
        pdf.close()
    return image


def _rapidocr_boxes(image: Any) -> list[Box]:
    import numpy as np

    result, _ = _engine()(np.asarray(image.convert("RGB")))
    boxes: list[Box] = []
    for quad, text, conf in result or []:
        xs = [p[0] for p in quad]
        ys = [p[1] for p in quad]
        boxes.append((min(xs), min(ys), max(xs), max(ys), str(text), float(conf)))
    return boxes


def tesseract_version() -> str:
    """Installed Tesseract version string (recorded in the parser version)."""
    res = subprocess.run(
        ["tesseract", "--version"],  # noqa: S607 - user-level install resolved via PATH
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return (res.stdout or res.stderr).split()[1]


def _tesseract_lines(image: Any) -> list[list[Box]]:
    """Word boxes grouped by Tesseract's own (block, paragraph, line) ids, in reading order.
    Using its line ids (not y-coordinates) keeps word order right on slightly rotated scans."""
    grouped: dict[tuple[int, int, int], list[Box]] = {}
    for key, box in _tesseract_words(image):
        grouped.setdefault(key, []).append(box)
    return [grouped[k] for k in sorted(grouped)]


def _tesseract_words(image: Any) -> list[tuple[tuple[int, int, int], Box]]:
    """Word boxes from the Tesseract CLI (TSV output). Local binary, temp file, hard timeout."""
    if shutil.which("tesseract") is None:
        raise RuntimeError("tesseract binary not found")
    with tempfile.TemporaryDirectory() as tmp:
        img = Path(tmp) / "page.png"
        image.save(img)
        res = subprocess.run(  # noqa: S603 - fixed local binary, temp file argument
            ["tesseract", str(img), "stdout", "--psm", "6", "-l", "eng", "tsv"],  # noqa: S607
            capture_output=True,
            text=True,
            # Tesseract writes UTF-8; without this Windows decodes with the locale code page and
            # "°" becomes "Â°" (exp_016: mojibake in 4 scans, quotes could never verify).
            encoding="utf-8",
            errors="replace",
            timeout=120,
            check=True,
        )
    words: list[tuple[tuple[int, int, int], Box]] = []
    for row in res.stdout.splitlines()[1:]:
        f = row.split("	")
        if len(f) < 12 or f[0] != "5" or not f[11].strip() or float(f[10]) < 0:
            continue  # level 5 = word; conf -1 = not a word
        x, y, w, h = (float(v) for v in f[6:10])
        key = (int(f[2]), int(f[3]), int(f[4]))
        words.append((key, (x, y, x + w, y + h, f[11].strip(), float(f[10]) / 100.0)))
    return words


def ocr_pdf_page(
    path: Path, page_index: int, dpi: int = 200, engine: str = "rapidocr"
) -> tuple[list[Block], float]:
    """OCR one rendered page with the configured engine; same block format for both engines."""
    image = _render(path, page_index, dpi)
    lines = (
        _tesseract_lines(image) if engine == "tesseract" else _group_lines(_rapidocr_boxes(image))
    )
    if not lines:
        return [], 0.0
    return _lines_to_blocks(lines, page_index, dpi / 72.0)


def _group_lines(boxes: list[Box]) -> list[list[Box]]:
    """Group phrase boxes into visual lines by vertical overlap (RapidOCR has no line ids)."""
    boxes = sorted(boxes, key=lambda b: ((b[1] + b[3]) / 2, b[0]))
    lines: list[list[Box]] = []
    for b in boxes:
        mid = (b[1] + b[3]) / 2
        if lines:
            last = lines[-1]
            last_mid = sum((x[1] + x[3]) / 2 for x in last) / len(last)
            if abs(mid - last_mid) < (b[3] - b[1]) * 0.6:
                last.append(b)
                continue
        lines.append([b])
    return lines


def _lines_to_blocks(
    lines: list[list[Box]], page_index: int, scale: float
) -> tuple[list[Block], float]:
    blocks: list[Block] = []
    confs: list[float] = []
    for i, ln in enumerate(lines):
        ln.sort(key=lambda b: b[0])
        parts = [ln[0][4]]
        for prev, cur in itertools.pairwise(ln):
            parts.append((" | " if cur[0] - prev[2] > 40 * scale / (200 / 72) else " ") + cur[4])
        text = "".join(parts).strip()
        # Confidence over tokens with letters/digits only: Tesseract gives table separators and
        # punctuation near-zero confidence even when they are right (calibration, Phase 2).
        scored = [b[5] for b in ln if any(c.isalnum() for c in b[4])] or [b[5] for b in ln]
        conf = sum(scored) / len(scored)
        confs.extend(scored)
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
