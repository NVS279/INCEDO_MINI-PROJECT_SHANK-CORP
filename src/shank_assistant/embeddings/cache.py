"""SQLite embedding cache keyed by sha256(model_id | prefix | text): re-ingesting unchanged
chunks (or rebuilding an index after an ACL-only change) costs no model inference."""

from __future__ import annotations

import hashlib
from array import array
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy import Engine

from shank_assistant.indexing.catalog import embedding_cache


def cache_key(model_id: str, text: str) -> str:
    return hashlib.sha256(f"{model_id}\x1f{text}".encode()).hexdigest()


class EmbeddingCache:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        self.hits = 0
        self.misses = 0

    def get_many(self, model_id: str, texts: Sequence[str]) -> dict[str, list[float]]:
        keys = {cache_key(model_id, t): t for t in texts}
        out: dict[str, list[float]] = {}
        with self._engine.connect() as conn:
            rows = conn.execute(
                sa.select(embedding_cache.c.key, embedding_cache.c.vector).where(
                    embedding_cache.c.key.in_(list(keys))
                )
            ).all()
        for key, blob in rows:
            out[keys[key]] = array("f", bytes(blob)).tolist()
        self.hits += len(out)
        self.misses += len(set(texts)) - len(out)
        return out

    def put_many(self, model_id: str, items: dict[str, list[float]]) -> None:
        if not items:
            return
        rows = [
            {
                "key": cache_key(model_id, t),
                "model": model_id,
                "dim": len(v),
                "vector": array("f", v).tobytes(),
            }
            for t, v in items.items()
        ]
        with self._engine.begin() as conn:
            for r in rows:
                conn.execute(embedding_cache.delete().where(embedding_cache.c.key == r["key"]))
            conn.execute(embedding_cache.insert(), rows)
