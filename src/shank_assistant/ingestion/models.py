"""Parser contract: every format parser returns the same `ParsedDocument` shape.

A block is the smallest citable unit (paragraph, list item, heading, table row, OCR line) with a
*locator* that says where it is in the original file (page + bbox, sheet + row, slide, line...).
Normalization later concatenates block texts into one document string and records each block's
character span, so a quote in an answer can be mapped back to an exact place in the source.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

BlockKind = Literal["heading", "paragraph", "list_item", "table_row", "ocr_line", "notes", "field"]


@dataclass
class Block:
    kind: BlockKind
    text: str
    section_path: tuple[str, ...]
    locator: dict[str, Any]
    # Filled by normalize(): span of this block inside ParsedDocument.text
    start: int = 0
    end: int = 0


@dataclass
class ParsedDocument:
    parser: str
    parser_version: str
    blocks: list[Block]
    page_count: int | None = None
    warnings: list[str] = field(default_factory=list)
    ocr_used: bool = False
    ocr_mean_confidence: float | None = None
    text: str = ""  # normalized full text, set by normalize()


class QuarantineError(Exception):
    """File must not be published/indexed; `reason` is a short machine code (e.g. 'encrypted')."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail
