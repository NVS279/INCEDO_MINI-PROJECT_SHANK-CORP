"""Build a staged index revision from PUBLISHED catalog chunks and activate it atomically.

Revision id = hash of (every published chunk's content hash + its access/version metadata +
embedder id/dim + chunker version). Any change to content, ACL, lifecycle or model therefore
produces a NEW collection; the old one is left untouched until the pointer switches, so a query
never sees a half-built or mixed-embedding index (spec 02-A "never mix embedding spaces").

Activation = one SQLite transaction writing `active_index` = {revision, collection, embedder,
dim, chunks}. Validation before activation: point count == chunk count. Failure => pointer not
moved (fail closed: queries keep using the last good revision, or get "unavailable").

Phase 3: the same build also writes the BM25 table `fts_<revision>` (retrieval/sparse.py) from the
same chunks, validated to the same row count BEFORE the pointer moves, so the dense and sparse
branches always describe one revision. An active revision built before Phase 3 gets its FTS table
on the next build call (no re-embedding).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from shank_assistant.core.errors import ValidationFailed
from shank_assistant.embeddings.base import Embedder
from shank_assistant.indexing.catalog import Catalog, ChunkRecord, DocumentRecord
from shank_assistant.indexing.fts import build_fts, fts_count
from shank_assistant.indexing.vector_store import OPEN_END, QdrantVectorStore, date_int

ACTIVE_KEY = "active_index"


@dataclass(frozen=True)
class ActiveIndex:
    revision: str
    collection: str
    embedder: str
    dim: int
    chunks: int


def payload_for(doc: DocumentRecord, chunk: ChunkRecord) -> dict[str, object]:
    return {
        "chunk_id": chunk.chunk_id,
        "doc_id": doc.doc_id,
        "owner": doc.owner,
        "classification": doc.classification,
        "lifecycle": doc.lifecycle,
        "read_principals": list(doc.read_principals),
        "deny_principals": list(doc.deny_principals),
        "authority": doc.authority,
        "policy_id": doc.policy_id or "",
        "policy_version": doc.policy_version or 0,
        "eff_from": date_int(doc.effective_from, 0),
        "eff_to": date_int(doc.effective_to, OPEN_END),
    }


def embed_input(doc: DocumentRecord, chunk: ChunkRecord, contextual: bool = True) -> str:
    """Contextual prefix (title + section) for the embedding only; cited text stays unchanged.
    `contextual=False` embeds the chunk text alone (Phase 2 ablation)."""
    if not contextual:
        return chunk.text
    section = chunk.section_path.split(" > ")[1:] if chunk.section_path else []
    return " > ".join([doc.title, *section]) + "\n" + chunk.text


def compute_revision(
    items: list[tuple[DocumentRecord, ChunkRecord]], embedder: Embedder, contextual: bool = True
) -> str:
    # The embedding-input policy is part of the vector-space identity: the same chunks embedded
    # differently must never share a collection.
    space = f"{embedder.model_id}|{embedder.dim}" + ("" if contextual else "|ctx=off")
    h = hashlib.sha256(space.encode())
    for doc, c in items:
        h.update(
            json.dumps(
                [c.chunk_id, c.content_hash, c.chunker, payload_for(doc, c)], sort_keys=True
            ).encode()
        )
    return h.hexdigest()[:12]


def _build_sparse(
    catalog: Catalog, rev: str, items: list[tuple[DocumentRecord, ChunkRecord]]
) -> None:
    rows = build_fts(catalog.engine, rev, items)
    if rows != len(items):
        raise ValidationFailed(f"sparse index fts_{rev} has {rows} rows, expected {len(items)}")


def get_active(catalog: Catalog) -> ActiveIndex | None:
    raw = catalog.get_meta(ACTIVE_KEY)
    return ActiveIndex(**json.loads(raw)) if raw else None


def build_and_activate(
    catalog: Catalog,
    embedder: Embedder,
    qdrant_path: Path,
    batch: int = 64,
    contextual: bool = True,
) -> tuple[ActiveIndex, bool]:
    """Returns (active index, built_new). Idempotent: unchanged corpus => no re-embedding."""
    items = catalog.published_chunks()
    rev = compute_revision(items, embedder, contextual)
    collection = f"chunks_{rev}"
    current = get_active(catalog)
    if current is not None and current.revision == rev:
        if fts_count(catalog.engine, rev) != current.chunks:
            _build_sparse(catalog, rev, items)
        return current, False
    with QdrantVectorStore(qdrant_path) as store:
        if not store.exists(collection):
            store.create(collection, embedder.dim)
            for i in range(0, len(items), batch):
                part = items[i : i + batch]
                vectors = embedder.embed_documents([embed_input(d, c, contextual) for d, c in part])
                store.upsert(
                    collection,
                    [c.chunk_id for _, c in part],
                    vectors,
                    [payload_for(d, c) for d, c in part],
                )
        n = store.count(collection)
    if n != len(items):
        raise ValidationFailed(f"index {collection} has {n} points, expected {len(items)}")
    _build_sparse(catalog, rev, items)
    active = ActiveIndex(rev, collection, embedder.model_id, embedder.dim, n)
    catalog.set_meta(ACTIVE_KEY, json.dumps(active.__dict__))
    return active, True
