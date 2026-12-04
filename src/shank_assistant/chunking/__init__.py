"""Chunkers are chosen by config (`chunking.name`) through this registry (Phase 2 adds more)."""

from __future__ import annotations

from shank_assistant.chunking.recursive import Chunk, RecursiveChunker
from shank_assistant.core.plugins import Registry

CHUNKERS: Registry[RecursiveChunker] = Registry("chunker")
CHUNKERS.register("recursive")(RecursiveChunker)

__all__ = ["CHUNKERS", "Chunk", "RecursiveChunker"]
