"""PDF parser: pdfplumber (MIT) for born-digital text, font sizes, line bboxes and tables;
pages without a text layer are rendered with pypdfium2 (Apache-2.0/BSD) and OCR'd.

Why not PyMuPDF: it is AGPL-licensed; pdfplumber + pypdfium2 keep the dependency licences
permissive (ADR 0007). Trade-off: pdfplumber is slower, irrelevant at this corpus size.

Layout heuristics (measured on the corpus, revisit in Phase 2):
  * a heading is a short line that is bold and >= 1.15x the median non-table font size,
    or any short line >= 1.6x that size;
  * lines in the bottom 7% of the page are footer boilerplate and skipped;
  * table rows become `Header: value | Header: value` blocks so headers stay with values.
"""

from __future__ import annotations

import statistics
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

from shank_assistant.ingestion.models import Block, BlockKind, ParsedDocument, QuarantineError

PARSER_VERSION = "pdf-1.2"  # 1.1: bold-aware headings; 1.2: unwrap pdfplumber errors
OcrPage = Callable[[Path, int], tuple[list[Block], float]]


def row_text(header: list[str], row: list[str]) -> str:
    cells = [f"{h}: {v}" if h else v for h, v in zip(header, row, strict=False) if v]
    return " | ".join(cells)


def _inside_any(
    boxes: list[tuple[float, float, float, float]], x0: float, top: float, x1: float, bottom: float
) -> bool:
    """True if the rectangle lies inside one of `boxes` (1 pt tolerance)."""
    return any(
        bx0 - 1 <= x0 and top >= btop - 1 and bottom <= bbot + 1 and x1 <= bx1 + 1
        for bx0, btop, bx1, bbot in boxes
    )


def _clean(cell: Any) -> str:
    return " ".join(str(cell).split()) if cell is not None else ""


def parse_pdf(path: Path, max_pages: int, ocr_page: OcrPage | None) -> ParsedDocument:
    import pdfplumber
    from pdfminer.pdfdocument import PDFPasswordIncorrect
    from pdfminer.pdfparser import PDFSyntaxError

    try:
        pdf = pdfplumber.open(str(path))
    except Exception as exc:  # pdfplumber wraps pdfminer errors in PdfminerException
        inner = exc.args[0] if exc.args and isinstance(exc.args[0], Exception) else exc
        names = f"{type(exc).__name__} {type(inner).__name__}".lower()
        if isinstance(inner, PDFPasswordIncorrect) or "encrypt" in names or "password" in names:
            raise QuarantineError("encrypted") from exc
        if isinstance(inner, PDFSyntaxError):
            raise QuarantineError("corrupt", "pdf syntax") from exc
        raise QuarantineError("corrupt", type(inner).__name__) from exc
    blocks: list[Block] = []
    warnings: list[str] = []
    confs: list[float] = []
    section: tuple[str, ...] = ()
    with pdf:
        if pdf.doc.encryption is not None:
            raise QuarantineError("encrypted")
        n_pages = len(pdf.pages)
        if n_pages > max_pages:
            raise QuarantineError("too_many_pages", str(n_pages))
        for pno, page in enumerate(pdf.pages, start=1):
            if not page.chars:
                if ocr_page is None:
                    raise QuarantineError("needs_ocr_unavailable", f"page {pno}")
                ocr_blocks, conf = ocr_page(path, pno - 1)
                confs.append(conf)
                for b in ocr_blocks:
                    if b.kind == "heading":
                        section = (
                            (b.text,)
                            if b.locator.get("level", 2) == 1
                            else ((*section[:1], b.text))
                        )
                    b.section_path = section
                blocks.extend(ocr_blocks)
                continue
            tables = page.find_tables()
            t_boxes = [t.bbox for t in tables]
            in_table = partial(_inside_any, t_boxes)

            sizes = [
                c["size"]
                for c in page.chars
                if not in_table(c["x0"], c["top"], c["x1"], c["bottom"])
            ]
            body = statistics.median(sizes) if sizes else 10.0
            items: list[tuple[float, str, Any]] = []
            for line in page.extract_text_lines(return_chars=True):
                x0, top, x1, bottom = line["x0"], line["top"], line["x1"], line["bottom"]
                if top > page.height * 0.93:
                    continue  # footer zone
                if in_table(x0, top, x1, bottom):
                    continue  # inside a table; emitted as rows below
                size = max(c["size"] for c in line["chars"])
                bold = all("bold" in str(c.get("fontname", "")).lower() for c in line["chars"])
                items.append((top, "line", (line["text"], size, (x0, top, x1, bottom), bold)))
            for t in tables:
                items.append((t.bbox[1], "table", t))
            items.sort(key=lambda it: it[0])
            for _, kind, payload in items:
                if kind == "table":
                    rows = [[_clean(c) for c in r] for r in payload.extract()]
                    if not rows:
                        continue
                    header = rows[0]
                    for r_i, r in enumerate(rows[1:], start=1):
                        text = row_text(header, r)
                        if text:
                            bbox = payload.rows[r_i].bbox if r_i < len(payload.rows) else None
                            blocks.append(
                                Block(
                                    "table_row",
                                    text,
                                    section,
                                    {
                                        "page": pno,
                                        "table_row": r_i,
                                        "bbox": [round(v, 1) for v in bbox] if bbox else None,
                                    },
                                )
                            )
                    continue
                text, size, bbox, bold = payload
                loc = {"page": pno, "bbox": [round(v, 1) for v in bbox]}
                if len(text) < 120 and ((bold and size >= body * 1.15) or size >= body * 1.6):
                    level = 1 if size >= body * 1.6 else 2
                    section = (text,) if level == 1 else ((*section[:1], text))
                    blocks.append(Block("heading", text, section, {**loc, "level": level}))
                elif (
                    blocks
                    and blocks[-1].kind == "paragraph"
                    and blocks[-1].locator["page"] == pno
                    and bbox[1] - blocks[-1].locator["bbox"][3] < size * 0.9
                ):
                    prev = blocks[-1]  # continuation line of the same paragraph
                    prev.text = f"{prev.text}\n{text}"
                    b = prev.locator["bbox"]
                    prev.locator["bbox"] = [
                        min(b[0], bbox[0]),
                        b[1],
                        max(b[2], bbox[2]),
                        round(bbox[3], 1),
                    ]
                else:
                    kind_: BlockKind = (
                        "list_item" if text.lstrip().startswith(("•", "-", "*")) else "paragraph"
                    )
                    blocks.append(Block(kind_, text, section, loc))
    doc = ParsedDocument(
        "pdfplumber", PARSER_VERSION, blocks, page_count=n_pages, warnings=warnings
    )
    if confs:
        doc.ocr_used = True
        doc.ocr_mean_confidence = round(sum(confs) / len(confs), 4)
    return doc
