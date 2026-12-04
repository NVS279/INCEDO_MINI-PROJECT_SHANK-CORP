"""Format writers: markup-lite elements -> native PDF / DOCX / PPTX / HTML / Markdown / scanned PDF.

Determinism matters (same facts + seed => same bytes => same SHA-256, so re-ingestion is a no-op):
  * ReportLab runs with `invariant=1` (no timestamps / random IDs);
  * Office files (DOCX/PPTX/XLSX are ZIPs) get fixed core properties and are re-zipped with a
    fixed entry timestamp by `normalize_zip`;
  * scans use a seeded noise generator and Pillow's bundled font.
Every file carries a visible "synthetic" banner (spec 01-D: label all synthetic content).
"""

from __future__ import annotations

import html
import random
import re
import zipfile
from datetime import datetime
from pathlib import Path

from shank_assistant.corpus.markup import Bullets, Element, Heading, Para, plain_lines

BANNER = "SYNTHETIC DOCUMENT - SHANK CORP is fictional; all names and values are invented."
FIXED_DT = datetime(2026, 12, 1, 0, 0, 0)
ZIP_DT = (2026, 12, 1, 0, 0, 0)


def normalize_zip(path: Path) -> None:
    """Rewrite a ZIP container with sorted entries and a fixed timestamp (stable hash)."""
    with zipfile.ZipFile(path) as zin:
        items = [(i.filename, zin.read(i.filename)) for i in zin.infolist()]
    # openpyxl stamps "modified" with the current time on save; pin it like the other fields.
    stamp = b"2026-12-01T00:00:00Z"
    items = [
        (
            n,
            re.sub(
                rb"(<dcterms:(?:created|modified)[^>]*>)[^<]*(<)", rb"\g<1>" + stamp + rb"\g<2>", d
            )
            if n == "docProps/core.xml"
            else d,
        )
        for n, d in items
    ]
    # [Content_Types].xml must stay first for Office; keep original order otherwise.
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name, data in items:
            info = zipfile.ZipInfo(name, date_time=ZIP_DT)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zout.writestr(info, data)


# ---- PDF (born digital) -------------------------------------------------------------------
def write_pdf(elements: list[Element], path: Path, title: str, doc_id: str) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        ListFlowable,
        ListItem,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        TableStyle,
    )
    from reportlab.platypus import Table as RLTable

    styles = getSampleStyleSheet()
    cell = styles["BodyText"].clone("cell", fontSize=8, leading=10)

    def footer(canvas: object, doc: object) -> None:
        c = canvas
        c.saveState()  # type: ignore[attr-defined]
        c.setFont("Helvetica", 7)  # type: ignore[attr-defined]
        c.drawString(15 * mm, 10 * mm, f"{doc_id} | {BANNER}")  # type: ignore[attr-defined]
        c.drawRightString(  # type: ignore[attr-defined]
            195 * mm,
            10 * mm,
            f"Page {c.getPageNumber()}",  # type: ignore[attr-defined]
        )
        c.restoreState()  # type: ignore[attr-defined]

    story: list[object] = []
    for el in elements:
        if isinstance(el, Heading):
            story.append(Paragraph(html.escape(el.text), styles[f"Heading{el.level}"]))
        elif isinstance(el, Para):
            story.append(Paragraph(html.escape(el.text), styles["BodyText"]))
        elif isinstance(el, Bullets):
            story.append(
                ListFlowable(
                    [ListItem(Paragraph(html.escape(i), styles["BodyText"])) for i in el.items],
                    bulletType="bullet",
                )
            )
        else:
            data = [[Paragraph(html.escape(c), cell) for c in row] for row in (el.header, *el.rows)]
            t = RLTable(data, repeatRows=1, hAlign="LEFT")
            t.setStyle(
                TableStyle(
                    [
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                        ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ]
                )
            )
            story += [t, Spacer(1, 4 * mm)]
    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        title=title,
        author="SHANK CORP (synthetic)",
        subject=doc_id,
        invariant=1,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=18 * mm,
    )
    doc.build(story, onFirstPage=footer, onLaterPages=footer)


# ---- DOCX ---------------------------------------------------------------------------------
def write_docx(elements: list[Element], path: Path, title: str, doc_id: str) -> None:
    import docx

    d = docx.Document()
    props = d.core_properties
    props.title, props.author, props.subject = title, "SHANK CORP (synthetic)", doc_id
    props.created = props.modified = FIXED_DT
    props.last_modified_by = "generator"
    props.revision = 1
    d.sections[0].header.paragraphs[0].text = f"{doc_id} | {BANNER}"
    for el in elements:
        if isinstance(el, Heading):
            d.add_heading(el.text, level=el.level)
        elif isinstance(el, Para):
            d.add_paragraph(el.text)
        elif isinstance(el, Bullets):
            for item in el.items:
                d.add_paragraph(item, style="List Bullet")
        else:
            t = d.add_table(rows=1 + len(el.rows), cols=len(el.header))
            t.style = "Table Grid"
            for r_i, row in enumerate((el.header, *el.rows)):
                for c_i, value in enumerate(row):
                    t.cell(r_i, c_i).text = value
    d.save(str(path))
    normalize_zip(path)


# ---- PPTX ---------------------------------------------------------------------------------
def write_pptx(elements: list[Element], path: Path, title: str, doc_id: str) -> None:
    from pptx import Presentation
    from pptx.util import Inches, Pt

    prs = Presentation()
    prs.core_properties.title = title
    prs.core_properties.author = "SHANK CORP (synthetic)"
    prs.core_properties.created = prs.core_properties.modified = FIXED_DT
    prs.core_properties.revision = 1

    first = prs.slides.add_slide(prs.slide_layouts[0])
    first.shapes.title.text = title
    first.placeholders[1].text = BANNER
    slide = None
    body = None
    for el in elements:
        if isinstance(el, Heading) and el.level == 1:
            continue  # used as deck title
        if isinstance(el, Heading):
            slide = prs.slides.add_slide(prs.slide_layouts[5])  # title only
            slide.shapes.title.text = el.text
            box = slide.shapes.add_textbox(Inches(0.6), Inches(1.5), Inches(8.8), Inches(5))
            body = box.text_frame
            body.word_wrap = True
            continue
        if slide is None or body is None:
            continue
        if isinstance(el, Para | Bullets):
            texts = [el.text] if isinstance(el, Para) else [f"• {i}" for i in el.items]
            for t in texts:
                p = body.paragraphs[0] if not body.paragraphs[0].text else body.add_paragraph()
                p.text = t
                p.font.size = Pt(16)
        else:
            rows, cols = 1 + len(el.rows), len(el.header)
            shape = slide.shapes.add_table(
                rows, cols, Inches(0.6), Inches(3.6), Inches(8.8), Inches(0.35 * rows)
            )
            for r_i, row in enumerate((el.header, *el.rows)):
                for c_i, value in enumerate(row):
                    cell = shape.table.cell(r_i, c_i)
                    cell.text = value
                    cell.text_frame.paragraphs[0].font.size = Pt(12)
    for s in prs.slides:
        notes = s.notes_slide.notes_text_frame
        notes.text = f"{doc_id} - synthetic training material"
    prs.save(str(path))
    normalize_zip(path)


# ---- HTML ---------------------------------------------------------------------------------
def write_html(elements: list[Element], path: Path, title: str, doc_id: str) -> None:
    out = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        f"<title>{html.escape(title)}</title>",
        # Inert script/style + an external image: parsers must drop/ignore them (spec 02-A).
        "<style>body{font-family:sans-serif}</style>",
        "<script>console.log('inert analytics placeholder');</script>",
        "</head><body>",
        f'<p class="banner">{html.escape(doc_id)} | {html.escape(BANNER)}</p>',
    ]
    for el in elements:
        if isinstance(el, Heading):
            out.append(f"<h{el.level}>{html.escape(el.text)}</h{el.level}>")
        elif isinstance(el, Para):
            out.append(f"<p>{html.escape(el.text)}</p>")
        elif isinstance(el, Bullets):
            out.append("<ul>" + "".join(f"<li>{html.escape(i)}</li>" for i in el.items) + "</ul>")
        else:
            head = "".join(f"<th>{html.escape(c)}</th>" for c in el.header)
            body = "".join(
                "<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in r) + "</tr>" for r in el.rows
            )
            out.append(f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>")
    out.append('<img src="https://example.invalid/tracker.png" alt="">')
    out.append("</body></html>")
    path.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")


# ---- Markdown / text ------------------------------------------------------------------------
def write_markdown(source_text: str, path: Path, doc_id: str) -> None:
    path.write_text(
        f"> {doc_id} | {BANNER}\n\n{source_text.strip()}\n", encoding="utf-8", newline="\n"
    )


# ---- Scanned PDF (image-only pages) --------------------------------------------------------
def write_scan(elements: list[Element], path: Path, doc_id: str, seed: int) -> None:
    """Rasterize text to noisy, slightly rotated grayscale pages (no text layer => needs OCR)."""
    import textwrap

    from PIL import Image, ImageDraw, ImageFont

    rng = random.Random(seed)
    width, height, margin, size = 1240, 1754, 90, 24  # A4 at 150 DPI
    font = ImageFont.load_default(size=size)
    lines: list[str] = [f"{doc_id} | {BANNER}", ""]
    for line in plain_lines(elements):
        lines += textwrap.wrap(line, 80) or [""]
    per_page = (height - 2 * margin) // (size + 12)
    pages = []
    for start in range(0, len(lines), per_page):
        img = Image.new("L", (width, height), 250)
        draw = ImageDraw.Draw(img)
        y = margin
        for line in lines[start : start + per_page]:
            draw.text((margin, y), line, fill=25, font=font)
            y += size + 12
        px = img.load()
        assert px is not None
        for _ in range(9000):  # salt-and-pepper speckle
            x, yy = rng.randrange(width), rng.randrange(height)
            px[x, yy] = rng.choice((70, 200))
        img = img.rotate(rng.uniform(-0.7, 0.7), fillcolor=250, resample=Image.Resampling.BICUBIC)
        pages.append(img)
    pages[0].save(
        path,
        "PDF",
        resolution=150.0,
        save_all=True,
        append_images=pages[1:],
        title=doc_id,
        author="SHANK CORP (synthetic scan)",
        creationDate=FIXED_DT.timetuple(),
        modDate=FIXED_DT.timetuple(),
    )
