"""Spreadsheet citation view (Phase 5): the cited row(s) with headers, neighbours and the cited
cells highlighted, plus sheet/row/column/source-version provenance.

Security/provenance contract (separate from SQL citations): the caller has already re-authorized
the document (can_read) and verified the quote against the indexed text; this module only reads
the ORIGINAL file at the catalog path to show surrounding cells. Cells are highlighted when their
"Header: value" text (the exact form the parser indexed, ingestion.parsers.pdf.row_text) occurs in
the verified quote. If the quote covers only part of a cell's text, the view is labelled
approximate — the cited evidence itself is still exact in the quote panel.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

from shank_assistant.indexing.catalog import DocumentRecord
from shank_assistant.ingestion.models import Block
from shank_assistant.ingestion.normalize import normalize_text
from shank_assistant.ingestion.parsers.tabular import _col, _fmt

CONTEXT_ROWS = 2  # neighbouring rows shown above/below the cited rows
MAX_COLS = 40


def _read_rows(path: Path, fmt: str, sheet: str) -> list[list[str]]:
    if fmt == "csv":
        return [[_fmt(v) for v in r] for r in csv.reader(io.StringIO(path.read_text("utf-8")))]
    from openpyxl import load_workbook

    wb = load_workbook(str(path), read_only=True, data_only=True)
    try:
        ws = wb[sheet] if sheet in wb.sheetnames else wb.worksheets[0]
        return [[_fmt(v) for v in r][:MAX_COLS] for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()


def spreadsheet_view(
    doc: DocumentRecord, path: Path, hit: list[Block], quote: str
) -> dict[str, Any] | None:
    rows_cited = sorted({int(b.locator["row"]) for b in hit if b.locator.get("row")})
    if not rows_cited or doc.format not in ("xlsx", "csv"):
        return None
    sheet = str(next((b.locator["sheet"] for b in hit if b.locator.get("sheet")), ""))
    try:
        grid = _read_rows(path, doc.format, sheet)
    except (OSError, KeyError, ValueError):
        return None
    if not grid:
        return None
    header = grid[0]
    q = normalize_text(quote)
    lo = max(2, rows_cited[0] - CONTEXT_ROWS)
    hi = min(len(grid), rows_cited[-1] + CONTEXT_ROWS)
    rows: list[dict[str, Any]] = []
    partial = False
    highlighted: list[str] = []
    for n in range(lo, hi + 1):
        values = grid[n - 1] if n - 1 < len(grid) else []
        cited = n in rows_cited
        cells = []
        for j, v in enumerate(values):
            h = header[j] if j < len(header) else ""
            unit = normalize_text(f"{h}: {v}" if h else v)
            on = cited and bool(v) and unit in q
            if cited and v and not on and normalize_text(v) in q:
                partial = True  # value quoted without its header form: approximate cell
                on = True
            if on:
                highlighted.append(f"{_col(j + 1)}{n}")
            cells.append({"value": v, "highlight": on})
        rows.append({"number": n, "cells": cells, "highlight": cited})
    if not highlighted:
        partial = True
    loc = (
        f"rows {rows_cited[0]}-{rows_cited[-1]}" if len(rows_cited) > 1 else f"row {rows_cited[0]}"
    )
    note = (
        "Highlighted cells are the verified quote (header and value as indexed)."
        if not partial
        else "Highlighting is approximate: the quote covers part of these row(s); the quoted "
        "text in the evidence panel is exact."
    )
    return {
        "kind": "spreadsheet",
        "title": doc.title,
        "sheet": sheet,
        "header": header,
        "rows": rows,
        "provenance": [
            ["Document", doc.doc_id],
            ["Sheet", sheet or "(CSV file)"],
            ["Cited", loc],
            ["Cells", ", ".join(highlighted[:30]) + ("…" if len(highlighted) > 30 else "") or "—"],
            ["Source version", f"sha256 {doc.sha256[:12]}"],
            ["Format", doc.format.upper()],
        ],
        "precision": "approximate" if partial else "exact",
        "precision_note": note,
        "truncated": False,
        "stale": False,
    }
