"""Embedder contract. `model_id` + `dim` identify the embedding space; an index built with one
space is never queried with another (index revision check in retrieval)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol


class Embedder(Protocol):
    model_id: str
    dim: int

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...
