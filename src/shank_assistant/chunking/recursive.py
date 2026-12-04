"""Baseline recursive, structure-aware chunker (Phase 1; Phase 2 compares alternatives).

How it works:
  1. Walk the normalized blocks in order and group them by section (heading path) and family
     (table rows vs prose), so a chunk never mixes two sections or a table with prose.
  2. Pack consecutive blocks into a chunk until `target_tokens`; a block bigger than
     `max_tokens` is split recursively at sentence boundaries, then at word boundaries.
  3. Prose chunks overlap by up to `overlap_tokens` (the tail sentences of the previous chunk) so
     a fact that straddles a boundary is still retrievable. Table chunks never overlap: each row
     already carries its own column headers.
Every chunk is an exact slice `doc.text[start:end]`, which is what makes quote verification and
source highlighting possible. The heading path is added only to the *embedding input*
(contextual prefix, `indexing.index_build.embed_input`), never to the displayed/cited text.

Token counts use a deterministic word+punctuation estimate (close to WordPiece counts for
English); the embedder truncates at 512 tokens, so max_tokens stays well below that.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from shank_assistant.ingestion.models import Block, ParsedDocument

_TOKEN = re.compile(r"\w+|[^\w\s]")
_SENTENCE_END = re.compile(r"(?<=[.!?;])\s+")


def count_tokens(text: str) -> int:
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


def _flush(spans: list[tuple[int, int, list[Block]]], cur: list[Block], start: int) -> None:
    """Close the chunk being packed (blocks `cur`, starting at offset `start`)."""
    if cur:
        spans.append((start, cur[-1].end, list(cur)))


def _family(b: Block) -> str:
    return "table" if b.kind == "table_row" else "prose"


def _merge_locators(blocks: list[Block]) -> dict[str, Any]:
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


class RecursiveChunker:
    name = "recursive"

    def __init__(
        self, target_tokens: int = 300, max_tokens: int = 380, overlap_tokens: int = 30
    ) -> None:
        if not 0 <= overlap_tokens < target_tokens <= max_tokens:
            raise ValueError("require 0 <= overlap < target <= max")
        self.target, self.max, self.overlap = target_tokens, max_tokens, overlap_tokens
        # 1.1: overlap also inside long paragraphs split by sentence.
        self.version = f"recursive-1.1:{target_tokens}/{max_tokens}/{overlap_tokens}"

    # -- span helpers -------------------------------------------------------------------------
    def _split_span(
        self, text: str, start: int, end: int, overlap: bool = False
    ) -> list[tuple[int, int]]:
        """Split [start,end) of `text` into spans of <= max tokens (sentences, then words).
        `overlap` (prose only): consecutive spans share up to `overlap_tokens` of sentences."""
        if count_tokens(text[start:end]) <= self.max:
            return [(start, end)]
        pieces: list[tuple[int, int]] = []
        cursor = start
        for m in _SENTENCE_END.finditer(text, start, end):
            pieces.append((cursor, m.start()))
            cursor = m.end()
        pieces.append((cursor, end))
        if len(pieces) == 1:  # one giant sentence: fall back to word windows
            words = [(m.start(), m.end()) for m in re.finditer(r"\S+", text[start:end])]
            spans, i = [], 0
            step = max(1, self.target)
            while i < len(words):
                j = min(len(words), i + step)
                spans.append((start + words[i][0], start + words[j - 1][1]))
                i = j
            return spans
        out: list[tuple[int, int]] = []
        cur_s, cur_e = pieces[0]
        for s, e in pieces[1:]:
            if count_tokens(text[cur_s:e]) <= self.target:
                cur_e = e
            else:
                out.extend(self._split_span(text, cur_s, cur_e, overlap))
                # Prose: the next piece re-starts at the last sentence(s) of this one.
                tail = self._tail(text, cur_s, cur_e) if overlap else None
                ok = tail is not None and cur_s < tail and count_tokens(text[tail:e]) <= self.max
                cur_s, cur_e = (tail if ok and tail is not None else s), e
        out.extend(self._split_span(text, cur_s, cur_e, overlap))
        return out

    def chunk(self, doc_id: str, title: str, doc: ParsedDocument) -> list[Chunk]:
        text = doc.text
        groups: list[list[Block]] = []
        for b in doc.blocks:
            if b.kind == "heading":
                groups.append([b])  # heading starts a new group and travels with its body
                continue
            if (
                groups
                and groups[-1]
                and groups[-1][-1].section_path == b.section_path
                and (_family(groups[-1][-1]) == _family(b) or groups[-1][-1].kind == "heading")
            ):
                groups[-1].append(b)
            else:
                groups.append([b])
        spans: list[tuple[int, int, list[Block]]] = []
        for g in groups:
            prose = _family(g[-1]) == "prose"
            cur: list[Block] = []
            cur_start = 0
            for b in g:
                if count_tokens(text[b.start : b.end]) > self.max:
                    _flush(spans, cur, cur_start)
                    cur = []
                    spans.extend(
                        (s, e, [b])
                        for s, e in self._split_span(text, b.start, b.end, _family(b) == "prose")
                    )
                    continue
                if cur and count_tokens(text[cur_start : b.end]) > self.target:
                    _flush(spans, cur, cur_start)
                    tail = self._tail(text, spans[-1][0], spans[-1][1]) if prose else None
                    ok = tail is not None and count_tokens(text[tail : b.end]) <= self.max
                    cur_start = tail if ok and tail is not None else b.start
                    cur = [b]
                    continue
                if not cur:
                    cur_start = b.start
                cur.append(b)
            _flush(spans, cur, cur_start)
        chunks: list[Chunk] = []
        for ordinal, (s, e, blocks) in enumerate(spans):
            body = text[s:e]
            section = blocks[-1].section_path
            digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
            chunks.append(
                Chunk(
                    chunk_id=f"{doc_id}#{ordinal:03d}-{digest[:8]}",
                    doc_id=doc_id,
                    ordinal=ordinal,
                    text=body,
                    start=s,
                    end=e,
                    section_path=section,
                    locator=_merge_locators([b for b in doc.blocks if b.end > s and b.start < e]),
                    token_count=count_tokens(body),
                    content_hash=digest,
                    chunker=self.version,
                )
            )
        return chunks

    def _tail(self, text: str, start: int, end: int) -> int | None:
        """Start offset of the last sentences of [start,end) that fit in overlap_tokens."""
        cuts = [m.end() for m in _SENTENCE_END.finditer(text, start, end)]
        for c in cuts:
            if count_tokens(text[c:end]) <= self.overlap:
                return c
        return None
