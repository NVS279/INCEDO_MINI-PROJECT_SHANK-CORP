"""Format dispatch: extension -> parser. Add a format by adding one entry here + tests."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from shank_assistant.core.config import IngestionConfig
from shank_assistant.ingestion.models import Block, ParsedDocument
from shank_assistant.ingestion.parsers import markup, office, pdf, tabular
from shank_assistant.ingestion.parsers.markup import parse_html, parse_json, parse_markdown
from shank_assistant.ingestion.parsers.office import parse_docx, parse_pptx
from shank_assistant.ingestion.parsers.pdf import parse_pdf
from shank_assistant.ingestion.parsers.tabular import parse_csv, parse_xlsx

OcrFn = Callable[[Path, int], tuple[list[Block], float]]

PARSER_VERSIONS = {
    ".pdf": pdf.PARSER_VERSION,
    ".docx": office.DOCX_VERSION,
    ".pptx": office.PPTX_VERSION,
    ".xlsx": tabular.XLSX_VERSION,
    ".csv": tabular.CSV_VERSION,
    ".html": markup.HTML_VERSION,
    ".htm": markup.HTML_VERSION,
    ".md": markup.MD_VERSION,
    ".txt": markup.MD_VERSION,
    ".json": markup.JSON_VERSION,
}


def parser_version(ext: str) -> str:
    """Version of the parser that handles `ext`; part of the idempotence key."""
    return PARSER_VERSIONS[ext.lower()]


def parse_file(path: Path, cfg: IngestionConfig, ocr: OcrFn | None) -> ParsedDocument:
    ext = path.suffix.lower()
    if ext == ".pdf":
        return parse_pdf(path, cfg.max_pages, ocr)
    if ext == ".docx":
        return parse_docx(path)
    if ext == ".pptx":
        return parse_pptx(path, cfg.max_pages)
    if ext == ".xlsx":
        return parse_xlsx(path)
    if ext == ".csv":
        return parse_csv(path)
    if ext in (".html", ".htm"):
        return parse_html(path)
    if ext in (".md", ".txt"):
        return parse_markdown(path)
    if ext == ".json":
        return parse_json(path)
    raise ValueError(f"no parser for {ext}")  # unreachable: safety.check_file allowlists first
