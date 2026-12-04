"""XLSX (openpyxl) and CSV (stdlib) parsers: one block per data row, rendered as
`Header: value | Header: value` so every chunk keeps its column names (spec 02-A: keep table
headers with rows, stable locators and units).

XLSX is opened read-only with `data_only=True`: formulas are NEVER evaluated; we read the cached
value Excel stored. A formula cell without a cached value is reported as a quality warning
instead of being silently treated as empty. External links and macros are never opened.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

from shank_assistant.ingestion.models import Block, ParsedDocument, QuarantineError
from shank_assistant.ingestion.parsers.pdf import row_text

XLSX_VERSION = "xlsx-1.0"
CSV_VERSION = "csv-1.0"


def _fmt(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if hasattr(value, "isoformat"):
        return str(value.isoformat())[:10]
    return " ".join(str(value).split())


def _col(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def parse_xlsx(path: Path) -> ParsedDocument:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(str(path), read_only=True, data_only=True)
        wb_formulas = load_workbook(str(path), read_only=True, data_only=False)
    except Exception as exc:
        raise QuarantineError("corrupt", f"xlsx: {type(exc).__name__}") from exc
    blocks: list[Block] = []
    warnings: list[str] = []
    try:
        for ws in wb.worksheets:
            rows = list(ws.iter_rows(values_only=True))
            frows = list(wb_formulas[ws.title].iter_rows(values_only=True))
            if not rows:
                continue
            header = [_fmt(v) for v in rows[0]]
            width = len(header)
            for r_no, (row, frow) in enumerate(zip(rows[1:], frows[1:], strict=False), start=2):
                values = [_fmt(v) for v in row]
                for v, f in zip(row, frow, strict=False):
                    if v is None and isinstance(f, str) and f.startswith("="):
                        warnings.append(f"{ws.title}!row{r_no}: formula without cached value")
                text = row_text(header, values)
                if text:
                    blocks.append(
                        Block(
                            "table_row",
                            text,
                            (ws.title,),
                            {
                                "sheet": ws.title,
                                "row": r_no,
                                "range": f"A{r_no}:{_col(width)}{r_no}",
                            },
                        )
                    )
    finally:
        wb.close()
        wb_formulas.close()
    return ParsedDocument("openpyxl", XLSX_VERSION, blocks, warnings=warnings)


def parse_csv(path: Path) -> ParsedDocument:
    text = path.read_text(encoding="utf-8")
    try:
        rows = list(csv.reader(io.StringIO(text)))
    except csv.Error as exc:
        raise QuarantineError("corrupt", "csv") from exc
    if not rows:
        return ParsedDocument("csv", CSV_VERSION, [])
    header = [_fmt(h) for h in rows[0]]
    blocks = [
        Block(
            "table_row", row_text(header, [_fmt(v) for v in r]), (path.stem,), {"row": i, "line": i}
        )
        for i, r in enumerate(rows[1:], start=2)
        if any(v.strip() for v in r)
    ]
    return ParsedDocument("csv", CSV_VERSION, blocks)
