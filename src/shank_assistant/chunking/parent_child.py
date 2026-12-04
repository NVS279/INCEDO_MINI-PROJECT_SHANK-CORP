"""Heading-aware parent-child chunker (Phase 2 candidate).

How it works:
  1. Parents follow the document's heading structure: each section (heading + its body, up to
     `parent_max` tokens) is a parent. A longer section is split into several parents at block
     boundaries; a block never belongs to two parents.
  2. Children are small, precise units packed inside ONE parent up to `child_tokens` (long
     paragraphs split at sentence boundaries; table rows packed whole, see base.py). Children are
     what we embed and search: small chunks match a question precisely.
  3. Each child records its parent span in `locator["parent"]`. When an answer needs more context,
     `retrieval.parent.expand_parents` returns the parent text (an exact slice of the same
     document) after re-checking access and version - never context the user may not read.

No overlap between children: the parent already supplies surrounding context.
"""

from __future__ import annotations

from shank_assistant.chunking.base import (
    Chunk,
    count_tokens,
    is_table,
    make_chunks,
    pack_rows,
    sentence_spans,
    word_windows,
)
from shank_assistant.ingestion.models import Block, ParsedDocument


class ParentChildChunker:
    name = "parent_child"

    def __init__(self, child_tokens: int = 300, parent_max: int = 1200) -> None:
        if not 0 < child_tokens < parent_max:
            raise ValueError("require 0 < child_tokens < parent_max")
        self.child, self.parent_max = child_tokens, parent_max
        self.version = f"parent_child-1.0:{child_tokens}/{parent_max}"

    def _parents(self, doc: ParsedDocument) -> list[list[Block]]:
        """Sections (split at headings), capped at parent_max tokens at block boundaries."""
        sections: list[list[Block]] = []
        for b in doc.blocks:
            if (
                b.kind == "heading"
                or not sections
                or sections[-1][-1].section_path != b.section_path
            ):
                sections.append([b])
            else:
                sections[-1].append(b)
        parents: list[list[Block]] = []
        text = doc.text
        for sec in sections:
            cur: list[Block] = []
            for b in sec:
                if cur and count_tokens(text[cur[0].start : b.end]) > self.parent_max:
                    parents.append(cur)
                    cur = []
                cur.append(b)
            if cur:
                parents.append(cur)
        return parents

    def _children(self, blocks: list[Block], text: str) -> list[tuple[int, int]]:
        spans: list[tuple[int, int]] = []
        cur: list[tuple[int, int]] = []  # prose pieces being packed

        def flush() -> None:
            if cur:
                spans.append((cur[0][0], cur[-1][1]))
                cur.clear()

        i = 0
        while i < len(blocks):
            b = blocks[i]
            if is_table(b):
                flush()
                j = i
                while j < len(blocks) and is_table(blocks[j]):
                    j += 1
                spans.extend((s, e) for s, e, _ in pack_rows(blocks[i:j], self.child, text))
                i = j
                continue
            pieces = [(b.start, b.end)]
            if count_tokens(text[b.start : b.end]) > self.child:
                pieces = []
                for s, e in sentence_spans(text, b.start, b.end):
                    if count_tokens(text[s:e]) > self.child:  # one giant sentence
                        pieces.extend(word_windows(text, s, e, self.child, 0))
                    else:
                        pieces.append((s, e))
            for s, e in pieces:
                if cur and count_tokens(text[cur[0][0] : e]) > self.child:
                    flush()
                cur.append((s, e))
            i += 1
        flush()
        return spans

    def chunk(self, doc_id: str, title: str, doc: ParsedDocument) -> list[Chunk]:
        spans: list[tuple[int, int]] = []
        extra: list[dict[str, object] | None] = []
        for p_no, parent in enumerate(self._parents(doc)):
            ps, pe = parent[0].start, parent[-1].end
            info: dict[str, object] = {
                "parent": {"id": f"{doc_id}#p{p_no:03d}", "start": ps, "end": pe}
            }
            for s, e in self._children(parent, doc.text):
                spans.append((s, e))
                extra.append(info)
        return make_chunks(doc_id, doc, spans, self.version, extra)
