"""DOCX (python-docx) and PPTX (python-pptx) parsers. Both read the XML only: no macros, no
embedded objects, no external links are opened or executed.

DOCX: body paragraphs and tables in document order; "Heading N" styles build the section path;
locator = paragraph index or (table, row). PPTX: per slide title -> section, text frames,
tables (row blocks) and speaker notes; locator = slide number (+ table row).
"""

from __future__ import annotations

from pathlib import Path

from shank_assistant.ingestion.models import Block, BlockKind, ParsedDocument, QuarantineError
from shank_assistant.ingestion.parsers.pdf import row_text

DOCX_VERSION = "docx-1.0"
PPTX_VERSION = "pptx-1.0"


def parse_docx(path: Path) -> ParsedDocument:
    import docx
    from docx.table import Table as DocxTable
    from docx.text.paragraph import Paragraph

    try:
        d = docx.Document(str(path))
    except Exception as exc:
        raise QuarantineError("corrupt", f"docx: {type(exc).__name__}") from exc
    blocks: list[Block] = []
    section: tuple[str, ...] = ()
    p_idx = t_idx = 0
    for item in d.iter_inner_content():
        if isinstance(item, Paragraph):
            p_idx += 1
            text = item.text.strip()
            if not text:
                continue
            style = (item.style.name if item.style is not None else "") or ""
            if style.startswith("Heading") or style == "Title":
                digits = "".join(ch for ch in style if ch.isdigit())
                level = int(digits) if digits else 1
                section = (*section[: level - 1], text) if level > 1 else (text,)
                blocks.append(Block("heading", text, section, {"paragraph": p_idx, "level": level}))
            else:
                kind: BlockKind = "list_item" if "List" in style else "paragraph"
                blocks.append(Block(kind, text, section, {"paragraph": p_idx}))
        elif isinstance(item, DocxTable):
            t_idx += 1
            rows = [[" ".join(c.text.split()) for c in r.cells] for r in item.rows]
            if not rows:
                continue
            for r_i, r in enumerate(rows[1:], start=1):
                text = row_text(rows[0], r)
                if text:
                    blocks.append(
                        Block("table_row", text, section, {"table": t_idx, "table_row": r_i})
                    )
    return ParsedDocument("python-docx", DOCX_VERSION, blocks)


def parse_pptx(path: Path, max_pages: int) -> ParsedDocument:
    from pptx import Presentation

    try:
        prs = Presentation(str(path))
    except Exception as exc:
        raise QuarantineError("corrupt", f"pptx: {type(exc).__name__}") from exc
    slides = list(prs.slides)
    if len(slides) > max_pages:
        raise QuarantineError("too_many_pages", str(len(slides)))
    blocks: list[Block] = []
    deck_title = ""
    for s_no, slide in enumerate(slides, start=1):
        title_shape = slide.shapes.title
        title = title_shape.text.strip() if title_shape is not None else ""
        if s_no == 1 and title:
            deck_title = title
        section = (deck_title, title) if title and title != deck_title else (deck_title,)
        if title:
            blocks.append(
                Block("heading", title, section, {"slide": s_no, "level": 1 if s_no == 1 else 2})
            )
        for shape in slide.shapes:
            if title_shape is not None and shape.shape_id == title_shape.shape_id:
                continue
            if shape.has_table:
                rows = [[" ".join(c.text.split()) for c in r.cells] for r in shape.table.rows]
                for r_i, r in enumerate(rows[1:], start=1):
                    text = row_text(rows[0], r)
                    if text:
                        blocks.append(
                            Block("table_row", text, section, {"slide": s_no, "table_row": r_i})
                        )
            elif shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    text = "".join(run.text for run in para.runs).strip()
                    if text:
                        kind: BlockKind = "list_item" if text.startswith("•") else "paragraph"
                        blocks.append(
                            Block(kind, text.lstrip("• ").strip(), section, {"slide": s_no})
                        )
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                blocks.append(Block("notes", notes, section, {"slide": s_no, "notes": True}))
    return ParsedDocument("python-pptx", PPTX_VERSION, blocks, page_count=len(slides))
