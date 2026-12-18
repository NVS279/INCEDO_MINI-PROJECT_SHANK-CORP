"""fastembed (ONNX Runtime, Apache-2.0) embedder for every catalogued model
(configs/embedders.yaml).

Why fastembed + ONNX: no PyTorch (hundreds of MB, slow import), INT8-quantized CPU inference.
Model files are fetched ONLY by `tasks.py fetch-models`; at runtime the model is loaded with
`local_files_only=True`, so a missing model fails loudly instead of silently downloading.

Model-specific input handling (Phase 2):
  * prefixes: BGE uses a query instruction, Nomic uses `search_query:` / `search_document:`,
    BGE-M3 none - all from the catalogue, applied here so call sites stay model-agnostic;
  * no silent truncation: fastembed's tokenizer truncates at the model limit. Before embedding,
    every input is tokenized WITHOUT truncation; anything longer than the limit raises
    `ValidationFailed` (the chunk is too long for this model - fix the chunk size, not the text);
  * vectors are L2-normalised (cosine distance); the dimension is checked on every batch.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from shank_assistant.core.config import embedder_catalogue
from shank_assistant.core.errors import ResourceUnavailable, ValidationFailed
from shank_assistant.embeddings.cache import EmbeddingCache

_REGISTERED: set[str] = set()


def register_custom(model: str) -> None:
    """Register a catalogued model that fastembed does not ship (e.g. the BGE-M3 int8 export)."""
    entry = embedder_catalogue().get(model, {})
    custom = entry.get("custom")
    if not custom or model in _REGISTERED:
        return
    from fastembed import TextEmbedding
    from fastembed.common.model_description import ModelSource, PoolingType

    known = {m["model"] for m in TextEmbedding.list_supported_models()}
    if model not in known:
        TextEmbedding.add_custom_model(
            model=model,
            pooling=PoolingType[custom["pooling"]],
            normalization=bool(custom["normalization"]),
            sources=ModelSource(hf=entry["hf_repo"]),
            dim=int(entry["dim"]),
            model_file=custom["model_file"],
            license=entry["license"],
            size_in_gb=entry["disk_mb"] / 1000,
        )
    _REGISTERED.add(model)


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
        max_tokens: int | None = None,
    ) -> None:
        self.model_id = model
        self.dim = dim
        self._cache_dir = cache_dir
        self._threads = threads
        self._batch = batch_size
        self._qp, self._dp = query_prefix, doc_prefix
        self._cache = cache
        self._model: Any = None
        self._counter: Any = None
        self.max_tokens = max_tokens

    def _load(self) -> Any:
        if self._model is None:
            from fastembed import TextEmbedding

            register_custom(self.model_id)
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

    def _token_counter(self) -> Any:
        """A copy of the model's own tokenizer with truncation and padding switched off."""
        if self._counter is None:
            from tokenizers import Tokenizer

            tok = self._load().model.tokenizer
            limit = (tok.truncation or {}).get("max_length")
            if limit and (self.max_tokens is None or limit < self.max_tokens):
                self.max_tokens = int(limit)  # the runtime would cut here: that is the real limit
            counter = Tokenizer.from_str(tok.to_str())
            counter.no_truncation()
            counter.no_padding()
            self._counter = counter
        return self._counter

    def token_lengths(self, texts: Sequence[str]) -> list[int]:
        return [len(e.ids) for e in self._token_counter().encode_batch(list(texts))]

    def _check_lengths(self, texts: Sequence[str]) -> None:
        lengths = self.token_lengths(texts)
        limit = self.max_tokens
        too_long = [n for n in lengths if limit is not None and n > limit]
        if too_long:
            raise ValidationFailed(
                f"{len(too_long)} input(s) up to {max(too_long)} tokens exceed the {limit}-token "
                f"limit of {self.model_id}; refusing to truncate (use smaller chunks)"
            )

    def _embed(self, texts: list[str]) -> list[list[float]]:
        self._check_lengths(texts)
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

    def embed_documents_uncached(self, texts: Sequence[str]) -> list[list[float]]:
        """P10 attachments: never written to the shared embedding cache (deletion is real)."""
        return self._embed([self._dp + t for t in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._embed([self._qp + text])[0]

    def release(self) -> None:
        """Drop the ONNX session (memory back to the OS before the next heavy stage)."""
        self._model = None
        self._counter = None
