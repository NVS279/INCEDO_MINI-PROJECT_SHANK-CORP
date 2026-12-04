"""Embedders: `embed_documents` / `embed_query` behind one protocol, chosen by config."""

from __future__ import annotations

from shank_assistant.core.config import Settings
from shank_assistant.embeddings.base import Embedder
from shank_assistant.embeddings.cache import EmbeddingCache
from shank_assistant.embeddings.fastembed_embedder import FastEmbedEmbedder
from shank_assistant.embeddings.hashing import HashingEmbedder


def make_embedder(settings: Settings, cache: EmbeddingCache | None = None) -> Embedder:
    e = settings.embedding
    if e.name == "hashing":
        return HashingEmbedder(dim=e.dim)
    return FastEmbedEmbedder(
        model=e.model,
        dim=e.dim,
        cache_dir=settings.embedding_cache_path,
        threads=e.threads,
        batch_size=e.batch_size,
        query_prefix=e.query_prefix,
        doc_prefix=e.doc_prefix,
        cache=cache,
        max_tokens=e.max_tokens,
    )


__all__ = ["Embedder", "EmbeddingCache", "make_embedder"]
