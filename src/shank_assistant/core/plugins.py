"""Named plugin registries so components are chosen by config, not by code edits.

Example (Phase 2): `CHUNKERS.register("heading")(HeadingChunker)` then
`CHUNKERS.create(cfg.chunker.name, **cfg.chunker.params)`. Swapping a chunker/embedder/reranker
for an experiment is then a one-line YAML change, which keeps experiments one-variable.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from shank_assistant.core.errors import ConfigError


class Registry[T]:
    def __init__(self, kind: str) -> None:
        self.kind = kind
        self._factories: dict[str, Callable[..., T]] = {}

    def register(self, name: str) -> Callable[[Callable[..., T]], Callable[..., T]]:
        def deco(factory: Callable[..., T]) -> Callable[..., T]:
            if name in self._factories:
                raise ConfigError(f"duplicate {self.kind} plugin: {name}")
            self._factories[name] = factory
            return factory

        return deco

    def create(self, name: str, **params: Any) -> T:
        try:
            factory = self._factories[name]
        except KeyError as exc:
            raise ConfigError(
                f"unknown {self.kind} plugin '{name}'; known: {self.names()}"
            ) from exc
        return factory(**params)

    def names(self) -> list[str]:
        return sorted(self._factories)
