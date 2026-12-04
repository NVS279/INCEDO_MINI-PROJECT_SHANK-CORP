"""Shared chunking primitives used by every chunker (Phase 2).

Contract (all chunkers): a chunk is an exact slice `doc.text[start:end]` of the normalized
document text, so citations and quote verification never depend on the chunker. Chunkers differ
only in WHERE they cut.

Table-aware processing is applied by every chunker (it is an enhancement, not a competing
strategy): consecutive `table_row` blocks form a table region; a row is never split across
chunks, rows of different tables never share a chunk, and table chunks do not overlap. Each row
already carries its column headers ("Grade: L3 | Per diem: INR 4,000"), so units and headers
travel with every row. `table_columns()` adds the column names to the embedding prefix.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from shank_assistant.ingestion.models import Block, ParsedDocument

_TOKEN = re.compile(r"\w+|[^\w\s]")
SENTENCE_END = re.compile(r"(?<=[.!?;])\s+")
_WORDS = re.compile(r"\S+")

Span = tuple[int, int, list[Block]]


def count_tokens(text: str) -> int:
    """Deterministic word+punctuation estimate (close to WordPiece counts for English). The
    embedder checks real tokenizer lengths before embedding (no silent truncation)."""
    return len(_TOKEN.findall(text))


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_id: str
    ordinal: int
    text: str
    start: int
    end: int
    section_path: tuple[str, ...]
    locator: dict[str, Any]
    token_count: int
    content_hash: str
    chunker: str


class Chunker(Protocol):
    name: str
    version: str

    def chunk(self, doc_id: str, title: str, doc: ParsedDocument) -> list[Chunk]: ...


def is_table(b: Block) -> bool:
    return b.kind == "table_row"


def merge_locators(blocks: Sequence[Block]) -> dict[str, Any]:
    loc: dict[str, Any] = {}
    for key in ("page", "slide", "row", "paragraph", "table_row", "element"):
        vals = sorted({b.locator[key] for b in blocks if key in b.locator})
        if vals:
            loc[f"{key}s"] = vals
    sheets = sorted({b.locator["sheet"] for b in blocks if "sheet" in b.locator})
    if sheets:
        loc["sheets"] = sheets
    lines = [b.locator["lines"] for b in blocks if "lines" in b.locator]
    if lines:
        loc["lines"] = [min(lr[0] for lr in lines), max(lr[1] for lr in lines)]
    boxes = [
        {"page": b.locator.get("page"), "bbox": b.locator["bbox"]}
        for b in blocks
        if b.locator.get("bbox")
    ]
    if boxes:
        loc["boxes"] = boxes
    ranges = [b.locator["range"] for b in blocks if "range" in b.locator]
    if ranges:
        loc["ranges"] = ranges
    confs = [b.locator["ocr_conf"] for b in blocks if "ocr_conf" in b.locator]
    if confs:
        loc["ocr_conf_min"] = min(confs)
    return loc


def table_columns(text: str) -> list[str]:
    """Column names of a table chunk ("A: x | B: y" rows) in first-seen order."""
    cols: list[str] = []
    for row in text.split("\n"):
        for cell in row.split(" | "):
            name, sep, _ = cell.partition(": ")
            if sep and name and name not in cols and len(name) <= 60:
                cols.append(name)
    return cols


@dataclass
class Region:
    """A maximal run of blocks that are all table rows (of one table) or all non-table."""

    table: bool
    blocks: list[Block]


def _table_id(b: Block) -> Any:
    return (b.locator.get("table"), b.locator.get("sheet"), b.locator.get("slide"), b.section_path)


def regions(doc: ParsedDocument, split_sections: bool = False) -> list[Region]:
    """Group blocks into table/prose regions. A new table starts when the table identity
    (table index / sheet / slide / section) changes. `split_sections`: prose regions also end
    at a section change (used by structure-aware chunkers)."""
    out: list[Region] = []
    for b in doc.blocks:
        cur = out[-1] if out else None
        if cur is not None and cur.table == is_table(b):
            last = cur.blocks[-1]
            same = (
                _table_id(last) == _table_id(b)
                if cur.table
                else (
                    not split_sections
                    or last.section_path == b.section_path
                    or last.kind == "heading"
                )
            )
            if same:
                cur.blocks.append(b)
                continue
        out.append(Region(is_table(b), [b]))
    return out


def pack_rows(rows: Sequence[Block], max_tokens: int, text: str) -> list[Span]:
    """Pack whole table rows into chunks of <= max_tokens (a single oversized row stays whole:
    splitting it would separate values from their column headers)."""
    spans: list[Span] = []
    cur: list[Block] = []
    for r in rows:
        if cur and count_tokens(text[cur[0].start : r.end]) > max_tokens:
            spans.append((cur[0].start, cur[-1].end, cur))
            cur = []
        cur.append(r)
    if cur:
        spans.append((cur[0].start, cur[-1].end, cur))
    return spans


def sentence_spans(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """Sentence boundaries inside [start, end) (falls back to the whole span)."""
    out: list[tuple[int, int]] = []
    cursor = start
    for m in SENTENCE_END.finditer(text, start, end):
        out.append((cursor, m.start()))
        cursor = m.end()
    out.append((cursor, end))
    return [(s, e) for s, e in out if e > s]


def word_windows(text: str, start: int, end: int, size: int, overlap: int) -> list[tuple[int, int]]:
    """Windows of ~`size` tokens over [start, end), cut at whitespace, `overlap` tokens shared."""
    # Whitespace-delimited words, so a cut never splits "4,000" or "POL-FIN-TRAVEL".
    words = [
        (m.start(), m.end(), count_tokens(m.group())) for m in _WORDS.finditer(text, start, end)
    ]
    spans: list[tuple[int, int]] = []
    i = 0
    while i < len(words):
        j, budget = i, 0
        while j < len(words) and (j == i or budget + words[j][2] <= size):
            budget += words[j][2]
            j += 1
        spans.append((words[i][0], words[j - 1][1]))
        if j >= len(words):
            break
        # Next window starts `overlap` tokens before this window's end (always moves forward).
        k, back = j, 0
        while k - 1 > i and back + words[k - 1][2] <= overlap:
            k -= 1
            back += words[k][2]
        i = k
    return spans


def make_chunks(
    doc_id: str,
    doc: ParsedDocument,
    spans: Sequence[tuple[int, int]],
    version: str,
    extra_locators: Sequence[dict[str, Any] | None] | None = None,
) -> list[Chunk]:
    """Turn [start, end) spans into Chunk records (trimmed to non-space, exact slices)."""
    text = doc.text
    chunks: list[Chunk] = []
    for i, (s0, e0) in enumerate(spans):
        s, e = s0, e0
        while s < e and text[s].isspace():
            s += 1
        while e > s and text[e - 1].isspace():
            e -= 1
        if e <= s:
            continue
        body = text[s:e]
        blocks = [b for b in doc.blocks if b.end > s and b.start < e]
        section = blocks[-1].section_path if blocks else ()
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
        loc = merge_locators(blocks)
        if extra_locators is not None and extra_locators[i]:
            loc.update(extra_locators[i] or {})
        ordinal = len(chunks)
        chunks.append(
            Chunk(
                chunk_id=f"{doc_id}#{ordinal:03d}-{digest[:8]}",
                doc_id=doc_id,
                ordinal=ordinal,
                text=body,
                start=s,
                end=e,
                section_path=section,
                locator=loc,
                token_count=count_tokens(body),
                content_hash=digest,
                chunker=version,
            )
        )
    return chunks
