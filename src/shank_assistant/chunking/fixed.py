"""Fixed-size chunker with overlap (Phase 2 candidate; the simplest strategy).

How it works: prose is cut into windows of `size` tokens that share `overlap` tokens with the
previous window (~10% is the usual starting point), ignoring headings and paragraphs. Cuts land
on whitespace, so a word or number is never split. With `table_aware` (default) table regions are
packed as whole rows instead (see chunking/base.py); `table_aware=False` exists only to measure
what table awareness is worth.

Strength: predictable sizes, no structure needed. Weakness: a window can start mid-section or
mix two topics, and the heading that names the topic may be in a different chunk.
"""

from __future__ import annotations

from shank_assistant.chunking.base import Chunk, make_chunks, pack_rows, regions, word_windows
from shank_assistant.ingestion.models import ParsedDocument


class FixedChunker:
    name = "fixed"

    def __init__(self, size: int = 300, overlap: int = 30, table_aware: bool = True) -> None:
        if not 0 <= overlap < size:
            raise ValueError("require 0 <= overlap < size")
        self.size, self.overlap, self.table_aware = size, overlap, table_aware
        self.version = f"fixed-1.0:{size}/{overlap}{'' if table_aware else '/no-table'}"

    def chunk(self, doc_id: str, title: str, doc: ParsedDocument) -> list[Chunk]:
        text = doc.text
        spans: list[tuple[int, int]] = []
        if not self.table_aware:
            return make_chunks(
                doc_id, doc, word_windows(text, 0, len(text), self.size, self.overlap), self.version
            )
        for reg in regions(doc):
            s, e = reg.blocks[0].start, reg.blocks[-1].end
            if reg.table:
                spans.extend((a, b) for a, b, _ in pack_rows(reg.blocks, self.size, text))
            else:
                spans.extend(word_windows(text, s, e, self.size, self.overlap))
        return make_chunks(doc_id, doc, spans, self.version)
