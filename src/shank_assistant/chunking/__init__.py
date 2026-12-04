"""Chunkers are chosen by config (`chunking.name` + `chunking.params`) through this registry.

Phase 2 candidates: fixed (+overlap), recursive (P1 baseline), parent_child (heading-aware),
semantic (embedding breakpoints). All are table-aware and return exact slices of the document
text; see chunking/base.py. A chunker with `needs_embedder = True` must be bound to the
embedder (`bind_chunker`) before use.
"""

from __future__ import annotations

from typing import Any

from shank_assistant.chunking.base import Chunk, Chunker, count_tokens
from shank_assistant.chunking.fixed import FixedChunker
from shank_assistant.chunking.parent_child import ParentChildChunker
from shank_assistant.chunking.recursive import RecursiveChunker
from shank_assistant.chunking.semantic import SemanticChunker
from shank_assistant.core.plugins import Registry
from shank_assistant.embeddings.base import Embedder

CHUNKERS: Registry[Chunker] = Registry("chunker")
CHUNKERS.register("recursive")(RecursiveChunker)
CHUNKERS.register("fixed")(FixedChunker)
CHUNKERS.register("parent_child")(ParentChildChunker)
CHUNKERS.register("semantic")(SemanticChunker)


def make_chunker(name: str, params: dict[str, Any], embedder: Embedder | None = None) -> Chunker:
    chunker = CHUNKERS.create(name, **params)
    if getattr(chunker, "needs_embedder", False):
        if embedder is None:
            raise ValueError(f"chunker {name} needs an embedder")
        chunker.bind(embedder.embed_documents, embedder.model_id)  # type: ignore[attr-defined]
    return chunker


__all__ = [
    "CHUNKERS",
    "Chunk",
    "Chunker",
    "FixedChunker",
    "ParentChildChunker",
    "RecursiveChunker",
    "SemanticChunker",
    "count_tokens",
    "make_chunker",
]
