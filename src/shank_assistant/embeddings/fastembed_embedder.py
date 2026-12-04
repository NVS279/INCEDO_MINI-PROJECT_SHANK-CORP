"""fastembed (ONNX Runtime, Apache-2.0) embedder; Phase 1 baseline model BGE-small-en-v1.5.

Why fastembed + ONNX: no PyTorch (hundreds of MB, slow import), INT8-quantized CPU inference,
~65 MB model on disk. Model files are fetched ONLY by `tasks.py fetch-models`; at runtime the
model is loaded with `local_files_only=True`, so a missing model fails loudly instead of
silently downloading. BGE recommends a query instruction prefix for retrieval; documents get
none. Vectors are L2-normalised by the model, so cosine similarity is the distance.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from shank_assistant.core.errors import ResourceUnavailable
from shank_assistant.embeddings.cache import EmbeddingCache


class FastEmbedEmbedder:
    def __init__(
        self,
        model: str,
        dim: int,
        cache_dir: Path,
        threads: int = 4,
        batch_size: int = 16,
        query_prefix: str = "",
        doc_prefix: str = "",
        cache: EmbeddingCache | None = None,
    ) -> None:
        self.model_id = model
        self.dim = dim
        self._cache_dir = cache_dir
        self._threads = threads
        self._batch = batch_size
        self._qp, self._dp = query_prefix, doc_prefix
        self._cache = cache
        self._model: Any = None

    def _load(self) -> Any:
        if self._model is None:
            from fastembed import TextEmbedding

            try:
                self._model = TextEmbedding(
                    self.model_id,
                    cache_dir=str(self._cache_dir),
                    threads=self._threads,
                    local_files_only=True,
                )
            except Exception as exc:  # missing files -> clear operator message
                raise ResourceUnavailable(
                    f"embedding model {self.model_id} not in {self._cache_dir}; "
                    "run `python scripts/tasks.py fetch-models`"
                ) from exc
        return self._model

    def _embed(self, texts: list[str]) -> list[list[float]]:
        vecs = [v.tolist() for v in self._load().embed(texts, batch_size=self._batch)]
        for v in vecs:
            if len(v) != self.dim:
                raise ResourceUnavailable(f"embedding dim {len(v)} != configured {self.dim}")
        return vecs

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        inputs = [self._dp + t for t in texts]
        found = self._cache.get_many(self.model_id, inputs) if self._cache else {}
        todo = [t for t in dict.fromkeys(inputs) if t not in found]
        if todo:
            new = dict(zip(todo, self._embed(todo), strict=True))
            if self._cache:
                self._cache.put_many(self.model_id, new)
            found.update(new)
        return [found[t] for t in inputs]

    def embed_query(self, text: str) -> list[float]:
        return self._embed([self._qp + text])[0]
