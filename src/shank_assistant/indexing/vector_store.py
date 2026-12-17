"""Dense vector store over embedded Qdrant with access/version payload filters.

The payload duplicates the access metadata needed to filter INSIDE the search (principals,
lifecycle, classification, effective-date window as yyyymmdd integers). The SQLite catalog
stays authoritative; the retriever re-checks every hit there.

Windows note (Phase 0): never `delete_collection` in local mode; every index revision gets a
new collection and the active one is selected by a pointer in `app_meta` (see index_build).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from shank_assistant.indexing.qdrant_local import open_local_qdrant

OPEN_END = 99991231
POINT_NS = uuid.UUID("5d0c6f0e-6a55-4b55-9b8a-5a4e5b2c1d01")


def date_int(iso: str | None, default: int) -> int:
    return int(iso.replace("-", "")) if iso else default


@dataclass(frozen=True)
class Hit:
    chunk_id: str
    doc_id: str
    score: float
    payload: dict[str, Any]


class QdrantVectorStore:
    """Single-owner embedded Qdrant. Use as a context manager so the files are released."""

    def __init__(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        self._client: Any = open_local_qdrant(path)

    def __enter__(self) -> QdrantVectorStore:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    def exists(self, collection: str) -> bool:
        return bool(self._client.collection_exists(collection))

    def create(self, collection: str, dim: int) -> None:
        from qdrant_client import models

        self._client.create_collection(
            collection,
            vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE),
        )

    def upsert(
        self,
        collection: str,
        ids: Sequence[str],
        vectors: Sequence[list[float]],
        payloads: Sequence[dict[str, Any]],
    ) -> None:
        from qdrant_client import models

        points = [
            models.PointStruct(id=str(uuid.uuid5(POINT_NS, cid)), vector=v, payload=p)
            for cid, v, p in zip(ids, vectors, payloads, strict=True)
        ]
        self._client.upsert(collection, points=points, wait=True)

    def vectors(
        self, collection: str, chunk_ids: Sequence[str]
    ) -> dict[str, tuple[str, list[float]]]:
        """chunk_id -> (stored embedding key, vector). The caller reuses a vector only when the
        key (hash of the exact embedded text + embedder) matches, so a publish re-embeds only
        new or changed chunks."""
        if not chunk_ids or not self.exists(collection):
            return {}
        by_point = {str(uuid.uuid5(POINT_NS, c)): c for c in chunk_ids}
        out: dict[str, tuple[str, list[float]]] = {}
        ids = list(by_point)
        for i in range(0, len(ids), 256):
            recs = self._client.retrieve(
                collection, ids=ids[i : i + 256], with_vectors=True, with_payload=["ekey"]
            )
            for rec in recs:
                key = (rec.payload or {}).get("ekey")
                if isinstance(key, str):
                    out[by_point[str(rec.id)]] = (key, list(rec.vector))
        return out

    def count(self, collection: str) -> int:
        return int(self._client.count(collection, exact=True).count)

    def search(
        self, collection: str, vector: list[float], flt: dict[str, Any], limit: int
    ) -> list[Hit]:
        from qdrant_client import models

        res = self._client.query_points(
            collection,
            query=vector,
            query_filter=models.Filter.model_validate(flt),
            limit=limit,
            with_payload=True,
        )
        return [
            Hit(
                str(p.payload["chunk_id"]),
                str(p.payload["doc_id"]),
                float(p.score),
                dict(p.payload),
            )
            for p in res.points
        ]

    def collections(self) -> list[str]:
        return sorted(c.name for c in self._client.get_collections().collections)
