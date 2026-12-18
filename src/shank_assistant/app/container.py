"""One place that wires settings to concrete components, so CLIs/tests/API share it.

`open_app()` runs DB migrations (idempotent), then returns the catalog, audit log, identity
directory and embedder. Model files are only *loaded*, never downloaded, from here.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine

from shank_assistant.auth.identity import Directory
from shank_assistant.core.audit import AuditLog
from shank_assistant.core.config import PROJECT_ROOT, ProviderSecrets, Settings, load_settings
from shank_assistant.core.db import make_engine
from shank_assistant.core.errors import ConfigError
from shank_assistant.core.resources import HeavyModelLock
from shank_assistant.embeddings import EmbeddingCache, make_embedder
from shank_assistant.embeddings.base import Embedder
from shank_assistant.generation.answer_service import AnswerService
from shank_assistant.generation.hosted_clients import GeminiClient, GroqClient, OpenRouterClient
from shank_assistant.generation.ollama_client import OllamaClient
from shank_assistant.generation.quota import Limits, QuotaTracker
from shank_assistant.generation.routed_llm import RoutedLLM
from shank_assistant.guardrails.egress import EgressPolicy
from shank_assistant.indexing.catalog import Catalog
from shank_assistant.reranking import make_reranker
from shank_assistant.retrieval.dense import DenseRetriever
from shank_assistant.retrieval.hybrid import HybridRetriever
from shank_assistant.retrieval.sparse import SparseIndex
from shank_assistant.sql.sandbox import SqlSandbox
from shank_assistant.sql.service import SqlAnswerService


@dataclass
class App:
    settings: Settings
    engine: Engine
    catalog: Catalog
    audit: AuditLog
    directory: Directory
    embedder: Embedder

    def close(self) -> None:
        self.engine.dispose()


def migrate(settings: Settings) -> None:
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "src/shank_assistant/migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{settings.sqlite_path.as_posix()}")
    command.upgrade(cfg, "head")


def open_app(settings: Settings | None = None) -> App:
    # Runtime is offline: model hubs must never be contacted implicitly (spec 02-E).
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    s = settings or load_settings()
    s.data_path.mkdir(parents=True, exist_ok=True)
    migrate(s)
    engine = make_engine(s.sqlite_path)
    return App(
        s,
        engine,
        Catalog(engine),
        AuditLog(engine),
        Directory(),
        make_embedder(s, EmbeddingCache(engine)),
    )


def build_retriever(app: App, keep_open: bool = False) -> HybridRetriever:
    """Dense branch + (if the strategy needs it) BM25 branch + optional reranker, from config."""
    s = app.settings
    dense = DenseRetriever(
        app.catalog, app.embedder, s.qdrant_path, s.retrieval, app.audit, keep_open=keep_open
    )
    sparse = SparseIndex(app.engine) if s.retrieval.strategy != "dense" else None
    return HybridRetriever(dense, sparse, s.retrieval, make_reranker(s), app.audit)


def build_answer_service(
    app: App, keep_alive: str | None = None, keep_open: bool = False
) -> AnswerService:
    """Wire retriever + local Ollama (through the egress policy) + verifier."""
    s = app.settings
    prov = s.providers[s.generation.provider]
    if prov.kind != "local" or not prov.enabled or prov.base_url is None:
        raise ConfigError("Phase 1 runs offline: generation provider must be enabled local Ollama")
    llm = OllamaClient(
        prov.base_url,
        s.generation.model,
        EgressPolicy(s),
        num_ctx=s.generation.num_ctx,
        keep_alive=keep_alive if keep_alive is not None else s.generation.keep_alive,
        timeout_s=s.generation.timeout_s,
        think=s.generation.think,
        num_thread=s.generation.num_thread,
    )
    retriever = build_retriever(app, keep_open=keep_open)
    return AnswerService(
        s,
        app.catalog,
        app.directory,
        retriever,
        build_routed(app, llm),
        app.audit,
        sql=build_sql_service(app),
    )


HOSTED_CLIENTS: dict[str, Any] = {
    "groq": GroqClient,
    "gemini": GeminiClient,
    "openrouter": OpenRouterClient,
}


def build_routed(app: App, local: OllamaClient) -> OllamaClient | RoutedLLM:
    """Phase 6: in hosted mode, eligible free providers (with a key) come first, local last.
    Offline mode, or no usable hosted provider, returns the local client unchanged."""
    s = app.settings
    if s.mode != "hosted" or not s.security_gate.hosted_approved:
        return local
    secrets = ProviderSecrets()
    policy = EgressPolicy(s)
    hosted = []
    for name, prov in s.providers.items():
        cls = HOSTED_CLIENTS.get(name)
        key = getattr(secrets, f"{name}_api_key", None)
        if cls is None or not prov.enabled or key is None or prov.model is None:
            continue  # missing key => that provider stays disabled; others continue
        hosted.append(
            (
                cls(
                    prov.model,
                    key,
                    policy,
                    prov.models_allowed,
                    reasoning_effort=prov.reasoning_effort,
                    max_output_tokens=prov.max_output_tokens,
                ),
                Limits(prov.rpm, prov.rpd, prov.tpm, prov.tpd),
            )
        )
    if not hosted:
        return local
    r = s.resources
    return RoutedLLM(
        hosted,
        local,
        policy,
        QuotaTracker(app.engine, app.audit),
        HeavyModelLock(s.lock_path, r.min_free_ram_gb, r.heavy_lock_timeout_s),
        s.generation.est_ram_gb,
        r.min_free_ram_gb,
        audit=app.audit,
        local_fallback=s.generation.local_fallback,
    )


def build_sql_service(app: App) -> SqlAnswerService | None:
    """Structured-data route (Phase 5). Absent business DB -> route disabled (documents only)."""
    s = app.settings
    if not s.sql.enabled or not s.business_db_path.exists():
        return None
    sandbox = SqlSandbox(s.business_db_path, app.directory, s.sql)
    return SqlAnswerService(sandbox, s.sql.display_rows)
