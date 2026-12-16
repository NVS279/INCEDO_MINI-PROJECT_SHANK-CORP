"""Server-side citation resolution: verified quote span -> where it is in the original source.

Input is only what the server itself stored after verification (doc_id + character span in the
document's normalized text + the verified quote). Nothing from the model or the browser (URL, page,
box) is trusted. Output says *how precise* the highlight is, and never claims more than it knows:

  exact        the highlighted region is the quoted text itself: PDF words matched one by one
               inside the block's box, a whole block quoted, or a character span in extracted text;
  approximate  only the verified *containing* block/chunk box is known (OCR line partly quoted,
               table row partly quoted, hyphenation differences, parse cache missing). The UI must
               label this as approximate (spec 02-C: "no invented exact box").

Blocks come from the content-addressed parse cache (never re-OCR at view time); the normalized
text is re-built and compared with the catalog's copy, so a stale cache cannot shift highlights.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from shank_assistant.citations.table_view import spreadsheet_view
from shank_assistant.indexing.catalog import Catalog, DocumentRecord
from shank_assistant.ingestion import safety
from shank_assistant.ingestion.models import Block
from shank_assistant.ingestion.normalize import normalize, normalize_text
from shank_assistant.ingestion.parse_cache import ParseCache
from shank_assistant.ingestion.parsers import parser_version

CONTEXT_CHARS = 450  # extracted text shown around the quote in the text viewer
BOX_TOLERANCE = 2.0  # PDF points: words may sit a hair outside the block box
PAGE_RENDER_SCALE = 1.6  # ~115 dpi PNG: readable, small


@dataclass
class PageHighlight:
    page: int
    width: float  # PDF points (boxes use the same top-left coordinate system)
    height: float
    boxes: list[list[float]] = field(default_factory=list)  # [x0, top, x1, bottom]


@dataclass
class SourceView:
    viewer: str  # "pdf_page" | "text"
    precision: str  # "exact" | "approximate"
    precision_note: str
    location: str  # human-readable: "Page 2 | Section …" / "Sheet Rates, row 4" / "Slide 3"
    pages: list[PageHighlight] = field(default_factory=list)
    text_before: str = ""
    text_quote: str = ""
    text_after: str = ""
    section: str = ""
    table: dict[str, Any] | None = None  # spreadsheet table view (citations/table_view.py)


class CitationResolver:
    def __init__(self, catalog: Catalog, parse_cache: ParseCache, root: Path) -> None:
        self.catalog, self.cache, self.root = catalog, parse_cache, root

    # -- blocks --------------------------------------------------------------------------------
    def _blocks(self, doc: DocumentRecord) -> list[Block] | None:
        """Normalized blocks with spans, or None if the cache is missing/stale (never re-parse:
        a scan would need OCR inside a web request)."""
        ext = Path(doc.file_relpath).suffix
        try:
            parsed = self.cache.get(doc.sha256, parser_version(ext))
        except (KeyError, ValueError, OSError):
            return None
        if parsed is None:
            return None
        parsed = normalize(parsed)
        if parsed.text != (doc.normalized_text or ""):
            return None  # different parse than the indexed one: do not guess positions
        return parsed.blocks

    def _path(self, doc: DocumentRecord) -> Path:
        return safety.safe_resolve(self.root, doc.file_relpath)

    # -- public --------------------------------------------------------------------------------
    def resolve(self, doc: DocumentRecord, span: tuple[int, int], quote: str) -> SourceView:
        text = doc.normalized_text or ""
        s, e = span
        if not (0 <= s < e <= len(text)) or text[s:e] != quote:
            raise ValueError("stored citation does not match the document text")
        blocks = self._blocks(doc)
        hit = [b for b in blocks or [] if b.end > s and b.start < e]
        location = _location(hit, doc) or "Extracted document text"
        before = text[max(0, s - CONTEXT_CHARS) : s]
        after = text[e : e + CONTEXT_CHARS]
        section = " > ".join(hit[0].section_path) if hit and hit[0].section_path else ""
        if doc.format in ("xlsx", "csv") and hit:
            table = spreadsheet_view(doc, self._path(doc), hit, quote)
            if table is not None:
                return SourceView(
                    "table",
                    table["precision"],
                    table["precision_note"],
                    location,
                    [],
                    before,
                    quote,
                    after,
                    section,
                    table,
                )
        if doc.format in ("pdf", "scan") and Path(doc.file_relpath).suffix.lower() == ".pdf":
            pages, exact = self._pdf_pages(doc, hit, s, e) if hit else self._chunk_boxes(doc, s, e)
            if pages:
                note = (
                    "Highlighted words are the verified quote."
                    if exact
                    else "Highlighted box is the verified block that contains the quote "
                    "(word positions unavailable for this part, e.g. scanned/OCR text or a "
                    "table row)."
                )
                return SourceView(
                    "pdf_page",
                    "exact" if exact else "approximate",
                    note,
                    location,
                    pages,
                    before,
                    quote,
                    after,
                    section,
                )
        return SourceView(
            "text",
            "exact",
            "Highlighted text is the verified quote in the extracted document text.",
            location,
            [],
            before,
            quote,
            after,
            section,
        )

    def render_page_png(self, doc: DocumentRecord, page: int) -> bytes:
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(str(self._path(doc)))
        try:
            if not 1 <= page <= len(pdf):
                raise ValueError("page out of range")
            img = pdf[page - 1].render(scale=PAGE_RENDER_SCALE).to_pil()
            buf = io.BytesIO()
            img.save(buf, format="PNG", optimize=True)
            return buf.getvalue()
        finally:
            pdf.close()

    # -- PDF mapping ---------------------------------------------------------------------------
    def _pdf_pages(
        self, doc: DocumentRecord, hit: list[Block], s: int, e: int
    ) -> tuple[list[PageHighlight], bool]:
        import pdfplumber

        pages: dict[int, PageHighlight] = {}
        exact = True
        with pdfplumber.open(str(self._path(doc))) as pdf:
            words_by_page: dict[int, list[dict[str, Any]]] = {}
            for b in hit:
                pno, bbox = b.locator.get("page"), b.locator.get("bbox")
                if not pno or not bbox or not 1 <= pno <= len(pdf.pages):
                    exact = False
                    continue
                pg = pdf.pages[pno - 1]
                ph = pages.setdefault(pno, PageHighlight(pno, float(pg.width), float(pg.height)))
                portion = (doc.normalized_text or "")[max(s, b.start) : min(e, b.end)]
                if max(s, b.start) == b.start and min(e, b.end) == b.end:
                    ph.boxes.append([float(v) for v in bbox])  # whole block quoted: box is exact
                    continue
                if "ocr_conf" not in b.locator and b.kind != "table_row":
                    if pno not in words_by_page:
                        words_by_page[pno] = pg.extract_words()
                    boxes = _match_words(words_by_page[pno], portion, bbox)
                    if boxes:
                        ph.boxes.extend(boxes)
                        continue
                exact = False  # partial OCR line / table row / unmatched: containing block only
                ph.boxes.append([float(v) for v in bbox])
        return [pages[k] for k in sorted(pages)], exact and bool(pages)

    def _chunk_boxes(self, doc: DocumentRecord, s: int, e: int) -> tuple[list[PageHighlight], bool]:
        """Parse cache unavailable: fall back to the chunk's stored boxes (approximate)."""
        import pdfplumber

        boxes: dict[int, list[list[float]]] = {}
        for c in self.catalog.chunks_for(doc.doc_id):
            if c.char_end > s and c.char_start < e:
                for bx in c.locator.get("boxes", []):
                    if bx.get("page") and bx.get("bbox"):
                        boxes.setdefault(int(bx["page"]), []).append(bx["bbox"])
        if not boxes:
            return [], False
        out = []
        with pdfplumber.open(str(self._path(doc))) as pdf:
            for pno in sorted(boxes):
                if 1 <= pno <= len(pdf.pages):
                    pg = pdf.pages[pno - 1]
                    out.append(PageHighlight(pno, float(pg.width), float(pg.height), boxes[pno]))
        return out, False


def _inside(w: dict[str, Any], bbox: list[float]) -> bool:
    t = BOX_TOLERANCE
    return bool(
        w["x0"] >= bbox[0] - t
        and w["x1"] <= bbox[2] + t
        and w["top"] >= bbox[1] - t
        and w["bottom"] <= bbox[3] + t
    )


def _match_words(
    words: list[dict[str, Any]], portion: str, bbox: list[float]
) -> list[list[float]] | None:
    """Find the quote portion as a consecutive run of page words inside the block box.
    Edge tokens may be partial words (a quote can start/end mid-word). Returns one box per line."""
    toks = normalize_text(portion).split(" ")
    if not toks or not toks[0]:
        return None
    cand = [w for w in words if _inside(w, bbox)]
    norm = [normalize_text(str(w["text"])) for w in cand]
    n = len(toks)
    for i in range(len(cand) - n + 1):
        ok = True
        for j, tok in enumerate(toks):
            wt = norm[i + j]
            if n == 1:
                ok = tok in wt
            elif j == 0:
                ok = wt.endswith(tok)
            elif j == n - 1:
                ok = wt.startswith(tok)
            else:
                ok = wt == tok
            if not ok:
                break
        if ok:
            return _line_boxes(cand[i : i + n])
    return None


def _line_boxes(words: list[dict[str, Any]]) -> list[list[float]]:
    lines: list[list[float]] = []
    for w in words:
        box = [float(w["x0"]), float(w["top"]), float(w["x1"]), float(w["bottom"])]
        if lines and abs(lines[-1][1] - box[1]) < 2.0:
            last = lines[-1]
            lines[-1] = [
                min(last[0], box[0]),
                min(last[1], box[1]),
                max(last[2], box[2]),
                max(last[3], box[3]),
            ]
        else:
            lines.append(box)
    return [[round(v, 1) for v in b] for b in lines]


def _location(hit: list[Block], doc: DocumentRecord) -> str:
    """Readable locator from the quoted blocks (page/slide/sheet+row/section)."""
    if not hit:
        return ""
    loc = hit[0].locator
    parts: list[str] = []
    pages = sorted({b.locator["page"] for b in hit if b.locator.get("page")})
    if pages:
        parts.append(f"Page {pages[0]}" if len(pages) == 1 else f"Pages {pages[0]}-{pages[-1]}")
    if loc.get("slide"):
        parts.append(f"Slide {loc['slide']}")
    if loc.get("sheet"):
        row = loc.get("row")
        parts.append(f"Sheet {loc['sheet']}" + (f", row {row}" if row else ""))
    elif loc.get("row"):
        parts.append(f"Row {loc['row']}")
    if loc.get("paragraph") is not None:
        parts.append(f"Paragraph {loc['paragraph']}")
    if loc.get("range"):
        parts.append(f"Cells {loc['range']}")
    if loc.get("lines"):
        parts.append(f"Lines {loc['lines'][0]}-{loc['lines'][1]}")
    if hit[0].section_path:
        parts.append("Section: " + " > ".join(hit[0].section_path))
    if "ocr_conf" in loc:
        parts.append("scanned (OCR) text")
    del doc
    return " | ".join(parts)
