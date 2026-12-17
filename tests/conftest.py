"""Test-wide safety net: no test may open a non-loopback network connection.

This makes "offline by default" a property of the whole suite, not just of individual tests.
Tests marked `live_provider` would need to opt out explicitly (none exist in Phase 0).
"""

from __future__ import annotations

import socket
from collections.abc import Iterator
from typing import Any

import pytest

from shank_assistant.core.config import Settings, load_settings

_LOOPBACK = {"127.0.0.1", "::1", "localhost"}
_real_connect = socket.socket.connect


def _guarded_connect(self: socket.socket, address: Any) -> Any:
    host = address[0] if isinstance(address, tuple) else address
    if host not in _LOOPBACK:
        raise RuntimeError(f"network access blocked in tests: {host}")
    return _real_connect(self, address)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> Iterator[None]:
    if request.node.get_closest_marker("live_provider") is None:
        monkeypatch.setattr(socket.socket, "connect", _guarded_connect)
    yield


@pytest.fixture
def offline_settings() -> Settings:
    return load_settings("offline")


@pytest.fixture
def hosted_settings() -> Settings:
    """Hypothetical post-Phase-6 settings with one eligible provider (tests only)."""
    return load_settings(
        "offline",
        overrides={
            "mode": "hosted",
            "security_gate": {"hosted_approved": True},
            "providers": {
                "gemini": {
                    "enabled": True,
                    "eligibility": "eligible",
                    "model": "test-model",
                    "models_allowed": ["test-model"],
                    "rpm": 5,
                    "rpd": 5,
                }
            },
        },
    )


# ---- Phase 1 shared fixtures: isolated master data, corpus and an ingested test app ----------
@pytest.fixture(scope="session")
def generated_dir(tmp_path_factory: pytest.TempPathFactory) -> Any:
    """Seeded employees/teams/roles written to a temp dir (git-ignored data not required)."""
    from shank_assistant.structured.master_data import generate_master, load_yaml, write_master_csvs

    out = tmp_path_factory.mktemp("generated")
    write_master_csvs(generate_master(load_yaml("facts.yaml")), out)
    return out


@pytest.fixture(scope="session")
def corpus_root(tmp_path_factory: pytest.TempPathFactory, generated_dir: Any) -> Any:
    """The 20 Phase 1 documents generated into a temp project root (+ metadata.csv)."""
    from shank_assistant.corpus.build import build_corpus

    root = tmp_path_factory.mktemp("corpus")
    result = build_corpus(
        "P1",
        out_root=root / "data" / "raw",
        metadata_path=root / "metadata.csv",
        generated_dir=generated_dir,
        rel_root=root,
    )
    assert result.errors == []
    return root


def make_test_settings(data_dir: Any) -> Settings:
    from shank_assistant.core.config import PROJECT_ROOT

    return load_settings(
        "offline",
        overrides={
            "app": {"data_dir": str(data_dir)},
            "embedding": {"name": "hashing", "model": "hashing", "dim": 256},
            "resources": {"min_free_ram_gb": 0.5, "heavy_lock_timeout_s": 5},
            "generation": {"model": "fake-llm", "est_ram_gb": 0.1},
            # OCR model is read from the real project cache if `fetch-models` was run.
            "ingestion": {"ocr_cache_dir": str(PROJECT_ROOT / "var" / "models" / "rapidocr")},
        },
    )


@pytest.fixture(scope="session")
def ingested(
    tmp_path_factory: pytest.TempPathFactory, corpus_root: Any, generated_dir: Any
) -> Iterator[Any]:
    """App with the full P1 corpus ingested, published and indexed (hashing embedder)."""
    app = build_ingested(tmp_path_factory.mktemp("var"), corpus_root, generated_dir)
    yield app
    app.close()


def build_ingested(data_dir: Any, corpus_root: Any, generated_dir: Any) -> Any:
    """Separate workspace builder: tests that MUTATE the catalog/index (Phase 6 governance)
    get their own copy instead of the shared session app."""
    import csv
    from datetime import date

    from shank_assistant.app.container import App, migrate
    from shank_assistant.auth.identity import Directory
    from shank_assistant.core.audit import AuditLog
    from shank_assistant.core.db import make_engine
    from shank_assistant.embeddings import EmbeddingCache, make_embedder
    from shank_assistant.indexing.catalog import Catalog
    from shank_assistant.indexing.index_build import build_and_activate
    from shank_assistant.ingestion.pipeline import Ingestor, default_uploader

    settings = make_test_settings(data_dir)
    migrate(settings)
    engine = make_engine(settings.sqlite_path)
    directory = Directory(generated_dir)
    app = App(
        settings,
        engine,
        Catalog(engine),
        AuditLog(engine),
        directory,
        make_embedder(settings, EmbeddingCache(engine)),
    )
    ing = Ingestor(
        settings, app.catalog, app.audit, directory, root=corpus_root, today=date(2026, 12, 1)
    )
    with open(corpus_root / "metadata.csv", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    results = [
        ing.ingest_item(directory.resolve(default_uploader(directory, r["owner"])), r) for r in rows
    ]
    build_and_activate(app.catalog, app.embedder, settings.qdrant_path)
    app.ingest_results = results  # type: ignore[attr-defined]
    app.ingestor = ing  # type: ignore[attr-defined]
    app.metadata_rows = rows  # type: ignore[attr-defined]
    return app


# ---- Phase 5: canonical business database built from the isolated master data ---------------
@pytest.fixture(scope="session")
def business_db(tmp_path_factory: pytest.TempPathFactory, generated_dir: Any) -> Any:
    from shank_assistant.sql.store import build_business_db

    path = tmp_path_factory.mktemp("biz") / "business.sqlite"
    build_business_db(path, generated_dir)
    return path
