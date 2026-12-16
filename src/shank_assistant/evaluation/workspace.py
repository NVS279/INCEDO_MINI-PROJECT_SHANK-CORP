"""Isolated experiment workspaces: one chunker/embedder configuration over the published corpus.

Why: comparing chunkers and embedders must never touch the production catalog or index (spec
02-A "separate temporary experiment collections ... one active primary production index").

A workspace = its own SQLite catalog + embedded Qdrant under var/experiments/ws/<key>/:
  1. Copy every PUBLISHED document record (ACL, classification, versions, lifecycle) from the
     production catalog - authorization metadata is copied, never re-derived.
  2. Re-parse each file through the parse cache (no repeated OCR), verify the file hash and the
     normalized text still match the production record (fail closed on drift), and chunk it with
     the experiment chunker.
  3. Build + activate an index with the experiment embedder (same revisioned build as production).
The normal DenseRetriever (Qdrant ACL/date filter, catalog re-authorization, version selection)
then runs unchanged on the workspace, so experiments measure the real security path.

Key = hash(corpus signature, chunking config, embedder id/dim, embedding-input policy): an
identical configuration re-uses its workspace; the embedding cache is shared (production DB)
so unchanged chunk texts are never re-embedded. `cleanup_workspaces` deletes unused ones.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psutil

from shank_assistant.app.container import App, migrate
from shank_assistant.chunking import make_chunker
from shank_assistant.core.audit import AuditLog
from shank_assistant.core.config import PROJECT_ROOT, Settings
from shank_assistant.core.db import make_engine
from shank_assistant.core.errors import ValidationFailed
from shank_assistant.embeddings import EmbeddingCache, make_embedder
from shank_assistant.indexing.catalog import Catalog
from shank_assistant.indexing.index_build import build_and_activate
from shank_assistant.ingestion import safety
from shank_assistant.ingestion.normalize import normalize
from shank_assistant.ingestion.pipeline import Ingestor, chunk_record

WS_DIR = Path("experiments") / "ws"  # relative to app.data_dir
MANIFEST = "manifest.json"


@dataclass
class Workspace:
    key: str
    path: Path
    app: App
    manifest: dict[str, Any]

    def close(self) -> None:
        self.app.close()


def corpus_signature(catalog: Catalog) -> str:
    """Hash of every published document's bytes, access metadata and versions."""
    h = hashlib.sha256()
    for d in sorted(catalog.list_documents("published"), key=lambda x: x.doc_id):
        h.update(
            json.dumps(
                [
                    d.doc_id,
                    d.sha256,
                    d.read_principals,
                    d.deny_principals,
                    d.classification,
                    d.effective_from,
                    d.effective_to,
                    d.policy_id,
                    d.policy_version,
                    # parser/OCR logic: a fixed parser (e.g. OCR UTF-8 decoding, ocr-2.2) must
                    # rebuild workspaces even though the source file bytes did not change
                    d.parser_version,
                ],
                default=str,
            ).encode()
        )
    return h.hexdigest()[:16]


def workspace_key(prod: Catalog, s: Settings) -> str:
    e = s.embedding
    ident = json.dumps(
        {
            "corpus": corpus_signature(prod),
            "chunking": s.chunking.model_dump(),
            "embedder": [e.name, e.model, e.dim, e.doc_prefix],
            "contextual_prefix": e.contextual_prefix,
            "ocr": s.ingestion.ocr_engine,
        },
        sort_keys=True,
    )
    return hashlib.sha256(ident.encode()).hexdigest()[:12]


def _workspace_settings(s: Settings, key: str) -> Settings:
    rel = (WS_DIR / key).as_posix()
    storage = s.storage.model_copy(
        update={"sqlite_file": f"{rel}/shank.db", "qdrant_dir": f"{rel}/qdrant"}
    )
    return s.model_copy(update={"storage": storage})


def _dir_bytes(p: Path) -> int:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def open_workspace(
    prod: App, exp_settings: Settings, rebuild: bool = False, root: Path = PROJECT_ROOT
) -> Workspace:
    """Open (building if needed) the workspace for `exp_settings`. Production is read-only here."""
    key = workspace_key(prod.catalog, exp_settings)
    ws_settings = _workspace_settings(exp_settings, key)
    path = ws_settings.data_path / WS_DIR / key
    if rebuild and path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)
    migrate(ws_settings)
    engine = make_engine(ws_settings.sqlite_path)
    # Shared embedding cache (production DB): identical inputs are embedded once across runs.
    embedder = make_embedder(ws_settings, EmbeddingCache(prod.engine))
    app = App(ws_settings, engine, Catalog(engine), AuditLog(engine), prod.directory, embedder)
    mpath = path / MANIFEST
    if mpath.is_file():
        # Idempotent: no re-embedding; adds the BM25 table to workspaces built before Phase 3.
        build_and_activate(
            app.catalog,
            app.embedder,
            ws_settings.qdrant_path,
            contextual=ws_settings.embedding.contextual_prefix,
        )
        return Workspace(key, path, app, json.loads(mpath.read_text(encoding="utf-8")))
    try:
        manifest = _build(prod, app, path, root)
    except Exception:
        app.close()
        raise
    mpath.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return Workspace(key, path, app, manifest)


def _build(prod: App, ws: App, path: Path, root: Path) -> dict[str, Any]:
    s = ws.settings
    proc = psutil.Process()
    t0 = time.perf_counter()
    chunker = make_chunker(s.chunking.name, s.chunking.params, ws.embedder)
    parser = Ingestor(s, ws.catalog, ws.audit, ws.directory, root=root, embedder=ws.embedder)
    docs = sorted(prod.catalog.list_documents("published"), key=lambda d: d.doc_id)
    n_chunks = 0
    tokens: list[int] = []
    for d in docs:
        file = safety.safe_resolve(root, d.file_relpath)
        check = safety.check_file(file, s.ingestion)
        if check.sha256 != d.sha256:
            raise ValidationFailed(f"{d.doc_id}: file changed since ingestion; re-ingest first")
        parsed = normalize(parser.parse(file, check.sha256))
        if parsed.text != (d.normalized_text or ""):
            raise ValidationFailed(f"{d.doc_id}: parse differs from production record")
        ws.catalog.upsert_document(d)
        chunks = chunker.chunk(d.doc_id, d.title, parsed)
        ws.catalog.replace_chunks(d.doc_id, [chunk_record(c) for c in chunks])
        n_chunks += len(chunks)
        tokens.extend(c.token_count for c in chunks)
    t_chunk = time.perf_counter() - t0
    t1 = time.perf_counter()
    active, _ = build_and_activate(
        ws.catalog, ws.embedder, s.qdrant_path, contextual=s.embedding.contextual_prefix
    )
    t_index = time.perf_counter() - t1
    mem = proc.memory_info()
    return {
        "built_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "chunking": s.chunking.model_dump(),
        "chunker_version": chunker.version,
        "embedder": s.embedding.model,
        "dim": s.embedding.dim,
        "contextual_prefix": s.embedding.contextual_prefix,
        "documents": len(docs),
        "chunks": n_chunks,
        "chunk_tokens_mean": round(sum(tokens) / max(1, len(tokens)), 1),
        "chunk_tokens_max": max(tokens, default=0),
        "chunk_seconds": round(t_chunk, 1),
        "index_seconds": round(t_index, 1),
        "index_bytes": _dir_bytes(Path(s.qdrant_path)),
        "collection": active.collection,
        # Windows reports the process peak working set; elsewhere fall back to current RSS.
        "build_peak_rss_gb": round(getattr(mem, "peak_wset", mem.rss) / 1024**3, 3),
    }


def list_workspaces(data_path: Path) -> list[dict[str, Any]]:
    root = data_path / WS_DIR
    out = []
    for p in sorted(root.glob("*")) if root.exists() else []:
        m = p / MANIFEST
        info = json.loads(m.read_text(encoding="utf-8")) if m.is_file() else {"incomplete": True}
        out.append({"key": p.name, "bytes": _dir_bytes(p), **info})
    return out


def cleanup_workspaces(data_path: Path, keep: set[str], dry_run: bool = True) -> list[str]:
    """Delete experiment workspaces whose key is not in `keep` (whole directories, after all
    clients are closed: never qdrant delete_collection, see indexing/qdrant_local.py)."""
    root = data_path / WS_DIR
    removed = []
    for p in sorted(root.glob("*")) if root.exists() else []:
        if p.name in keep:
            continue
        removed.append(p.name)
        if not dry_run:
            shutil.rmtree(p)
    return removed
