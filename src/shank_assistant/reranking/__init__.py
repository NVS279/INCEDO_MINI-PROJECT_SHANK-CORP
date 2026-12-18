"""Cross-encoder reranking (Phase 3, ADR 0015).

A bi-encoder (the embedder) scores query and chunk independently; a cross-encoder reads the pair
together and is much better at deciding WHICH of 30 plausible candidates answers the question,
at the cost of one model pass per pair. It runs only on the already-authorized, version-selected
fused pool, so it can never see (or leak) a chunk the user may not read.

Resource rules (spec 03-B): the model is lazy-loaded through the shared HeavyModelLock with a RAM
estimate from configs/rerankers.yaml; heavy models are unloaded after each call (keep_resident
False) so they never overlap with the local LLM. If the model is missing or RAM is short, the
caller keeps the fused order and records `rerank_unavailable` (safe degradation, no security
check is skipped).
"""

from __future__ import annotations

import gc
import time
from collections.abc import Callable
from typing import Protocol

from shank_assistant.core.config import RerankConfig, Settings, reranker_catalogue
from shank_assistant.core.errors import ResourceUnavailable
from shank_assistant.core.resources import HeavyModelLock


class Reranker(Protocol):
    name: str

    def score(self, query: str, passages: list[str]) -> list[float]: ...

    def unload(self) -> None: ...


class FastEmbedReranker:
    """fastembed TextCrossEncoder (ONNX Runtime, CPU) with admission control and lazy unload."""

    def __init__(
        self, cfg: RerankConfig, settings: Settings, lock: HeavyModelLock | None = None
    ) -> None:
        cat = reranker_catalogue()
        if cfg.model not in cat:
            raise ValueError(f"reranker {cfg.model!r} not in configs/rerankers.yaml")
        self.entry = cat[cfg.model]
        self.name = cfg.model
        self.cfg = cfg
        self._cache = str(settings.data_path / cfg.cache_dir)
        r = settings.resources
        self._lock = lock or HeavyModelLock(
            settings.lock_path, r.min_free_ram_gb, r.heavy_lock_timeout_s
        )
        self._model: object | None = None
        self.last_load_s = 0.0
        # P9: frees RAM (e.g. unloads a warm LLM) INSIDE the admission lock; set by AnswerService
        self.make_room: Callable[[], object] | None = None

    def _load(self) -> object:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        t = time.perf_counter()
        try:
            model = TextCrossEncoder(
                self.entry["fastembed_name"],
                cache_dir=self._cache,
                threads=self.cfg.threads,
                local_files_only=True,  # never download at query time (fetch-models only)
            )
        except Exception as exc:  # model not fetched / corrupt: degrade, never invent scores
            raise ResourceUnavailable(f"reranker {self.name} unavailable: {exc}") from exc
        if self.cfg.max_length is not None:
            tok = getattr(getattr(model, "model", None), "tokenizer", None)
            if tok is None:  # fastembed internals changed: refuse rather than silently ignore
                raise ResourceUnavailable(f"reranker {self.name}: cannot apply max_length")
            tok.enable_truncation(max_length=self.cfg.max_length)
        self.last_load_s = time.perf_counter() - t
        return model

    def score(self, query: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        est = float(self.entry["est_ram_gb"])
        with self._lock.admit(
            self.name, est, est if self._model is not None else 0.0, make_room=self.make_room
        ):
            if self._model is None:
                self._model = self._load()
            scores = list(
                self._model.rerank(query, passages, batch_size=self.cfg.batch_size)  # type: ignore[attr-defined]
            )
            if not self.cfg.keep_resident:
                self.unload()
        return [float(s) for s in scores]

    def unload(self) -> None:
        self._model = None
        gc.collect()


def make_reranker(settings: Settings, lock: HeavyModelLock | None = None) -> Reranker | None:
    cfg = settings.reranking
    if cfg.name == "none":
        return None
    return FastEmbedReranker(cfg, settings, lock)
