"""Semantic chunker (Phase 2 candidate): cut where the topic changes, measured by embeddings.

How it works:
  1. Split prose into units (blocks; long blocks into sentences).
  2. Embed every unit with the configured embedder (the same model used for retrieval, through
     the embedding cache - no extra model and no LLM).
  3. Similarity of each unit to the next = cosine of their vectors. A cut is made where the
     similarity falls in the lowest `breakpoint_percentile` % of the document (a topic shift),
     and always before `max_tokens` would be exceeded. Pieces smaller than `min_tokens` are merged
     into their neighbour.
Headings are ordinary units here (that is the difference from the heading-aware chunker).
Table regions are packed as whole rows (table-aware, base.py).

Cost: one embedding per unit at ingestion (cached). Risk: on short, uniform documents
similarities are all high, so cuts fall back to the size limit.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence

from shank_assistant.chunking.base import (
    Chunk,
    count_tokens,
    make_chunks,
    pack_rows,
    regions,
    sentence_spans,
    word_windows,
)
from shank_assistant.ingestion.models import ParsedDocument

EmbedFn = Callable[[Sequence[str]], list[list[float]]]


def _cos(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


class SemanticChunker:
    name = "semantic"
    needs_embedder = True

    def __init__(
        self, max_tokens: int = 300, min_tokens: int = 60, breakpoint_percentile: int = 25
    ) -> None:
        if not 0 < min_tokens < max_tokens or not 0 < breakpoint_percentile < 100:
            raise ValueError("invalid semantic chunker parameters")
        self.max, self.min, self.pct = max_tokens, min_tokens, breakpoint_percentile
        self._embed: EmbedFn | None = None
        self._embedder_id = "unbound"
        self.version = self._make_version()

    def _make_version(self) -> str:
        return f"semantic-1.0:{self.max}/{self.min}/p{self.pct}/{self._embedder_id}"

    def bind(self, embed_documents: EmbedFn, embedder_id: str) -> None:
        """Attach the embedder used to find breakpoints (part of the version: other model,
        other cuts)."""
        self._embed, self._embedder_id = embed_documents, embedder_id
        self.version = self._make_version()

    def _units(self, text: str, s: int, e: int, blocks: list) -> list[tuple[int, int]]:  # type: ignore[type-arg]
        units: list[tuple[int, int]] = []
        for b in blocks:
            if count_tokens(text[b.start : b.end]) <= self.max // 2:
                units.append((b.start, b.end))
                continue
            for a, z in sentence_spans(text, b.start, b.end):
                if count_tokens(text[a:z]) > self.max:
                    units.extend(word_windows(text, a, z, self.max // 2, 0))
                else:
                    units.append((a, z))
        return units

    def _cut(self, text: str, units: list[tuple[int, int]]) -> list[tuple[int, int]]:
        if self._embed is None:
            raise RuntimeError("semantic chunker needs bind(embedder) before use")
        if len(units) == 1:
            return units
        vecs = self._embed([text[s:e] for s, e in units])
        sims = [_cos(vecs[i], vecs[i + 1]) for i in range(len(units) - 1)]
        ordered = sorted(sims)
        threshold = ordered[max(0, min(len(ordered) - 1, len(ordered) * self.pct // 100))]
        spans: list[tuple[int, int]] = []
        start = units[0][0]
        end = units[0][1]
        for i in range(1, len(units)):
            s, e = units[i]
            size_now = count_tokens(text[start:end])
            topic_shift = sims[i - 1] <= threshold and size_now >= self.min
            if topic_shift or count_tokens(text[start:e]) > self.max:
                spans.append((start, end))
                start = s
            end = e
        spans.append((start, end))
        # Merge a too-small tail into its predecessor when it still fits.
        if (
            len(spans) > 1
            and count_tokens(text[spans[-1][0] : spans[-1][1]]) < self.min
            and count_tokens(text[spans[-2][0] : spans[-1][1]]) <= self.max
        ):
            spans[-2:] = [(spans[-2][0], spans[-1][1])]
        return spans

    def chunk(self, doc_id: str, title: str, doc: ParsedDocument) -> list[Chunk]:
        text = doc.text
        spans: list[tuple[int, int]] = []
        for reg in regions(doc):
            if reg.table:
                spans.extend((a, b) for a, b, _ in pack_rows(reg.blocks, self.max, text))
            else:
                s, e = reg.blocks[0].start, reg.blocks[-1].end
                spans.extend(self._cut(text, self._units(text, s, e, reg.blocks)))
        return make_chunks(doc_id, doc, spans, self.version)
