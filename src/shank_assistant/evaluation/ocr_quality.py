"""OCR extraction quality against known ground truth (spec 02-A "measure OCR errors").

The corpus scans are rasterized from text we generated, so the exact expected text is known.
Metrics (lower is better):
  WER        word edit distance / reference words (lower-cased, punctuation stripped)
  glued      reference word pairs that OCR returned as ONE token ("Travelrequires"): this is what
             breaks keyword search and exact-quote verification
Engines compared on the same rendered page images: RapidOCR (current) and Tesseract (CLI, if
installed). Used to decide whether OCR changes are justified by evidence, not by reputation.
"""

from __future__ import annotations

import itertools
import re
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path

_WORD = re.compile(r"[a-z0-9]+(?:[.,][0-9]+)*")


def words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def edit_distance(a: Sequence[str], b: Sequence[str]) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def wer(reference: str, hypothesis: str) -> float:
    ref = words(reference)
    return edit_distance(ref, words(hypothesis)) / max(1, len(ref))


def glued_pairs(reference: str, hypothesis: str) -> int:
    """Count adjacent reference word pairs that appear glued together in the hypothesis."""
    ref = words(reference)
    hyp = set(words(hypothesis))
    return sum(1 for a, b in itertools.pairwise(ref) if a + b in hyp and len(a) > 1 and len(b) > 1)


def tesseract_available() -> bool:
    return shutil.which("tesseract") is not None


def render_pages(pdf_path: Path, dpi: int) -> list[object]:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(pdf_path))
    try:
        out = []
        for i in range(len(pdf)):
            page = pdf[i]
            out.append(page.render(scale=dpi / 72.0, grayscale=True).to_pil())
            page.close()
        return out
    finally:
        pdf.close()


def tesseract_text(images: list[object], psm: int = 6) -> str:
    """Run the Tesseract CLI on each page image (local binary; no network)."""
    texts = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, img in enumerate(images):
            p = Path(tmp) / f"p{i}.png"
            img.save(p)  # type: ignore[attr-defined]
            res = subprocess.run(  # noqa: S603 - fixed local binary, temp file argument
                ["tesseract", str(p), "stdout", "--psm", str(psm), "-l", "eng"],  # noqa: S607
                capture_output=True,
                text=True,
                timeout=120,
                check=True,
            )
            texts.append(res.stdout)
    return "\n".join(texts)
