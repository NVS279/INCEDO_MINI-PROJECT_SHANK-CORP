"""Claim-level NLI (Phase 7): does the cited source text entail, contradict or not address a claim?

Model: cross-encoder/nli-deberta-v3-xsmall (Apache-2.0, 22M backbone params), INT8 ONNX export
from the model's own repository, pinned revision, loaded with `local_files_only` semantics (the
files are fetched only by `tasks.py fetch-models --nli`). ~90 MB on disk, ~0.3 GB RAM, ~20-60 ms
per pair on this CPU (measured in docs/experiments/p7/).

How it is used (generation/verification.py): NLI is a SECONDARY signal. Deterministic checks
(quote exists, numbers, units, entities, claim form) run first and always win; NLI can only
REMOVE a claim (high-confidence contradiction, or a negation flip the deterministic check found
and NLI does not resolve as entailment). It can never rescue a claim a deterministic check
dropped, and semantic similarity never overrides a deterministic contradiction. Table rows
("Grade: L3 | Per diem: 4,000") are mostly "neutral" for an NLI model, so "neutral" is NOT a
failure signal. Runs locally only: protected text never leaves the machine.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from shank_assistant.core.resources import available_ram_gb

LABELS = ("contradiction", "entailment", "neutral")


@dataclass(frozen=True)
class NliScore:
    contradiction: float
    entailment: float
    neutral: float

    @property
    def label(self) -> str:
        vals = (self.contradiction, self.entailment, self.neutral)
        return LABELS[int(np.argmax(vals))]


class NliModel:
    """Lazy ONNX NLI cross-encoder. Thread-safe; `unload()` frees the session."""

    def __init__(self, model_dir: Path, onnx_file: str, max_tokens: int = 256,
                 min_free_ram_gb: float = 0.6) -> None:  # fmt: skip
        self._dir, self._file, self._max = model_dir, onnx_file, max_tokens
        self._min_free = min_free_ram_gb
        self._lock = threading.Lock()
        self._session: Any = None
        self._tok: Any = None
        self._order: tuple[int, int, int] = (0, 1, 2)

    def available(self) -> bool:
        return (self._dir / self._file).is_file() and (self._dir / "tokenizer.json").is_file()

    def _load(self) -> None:
        import onnxruntime as ort  # type: ignore[import-untyped]
        from tokenizers import Tokenizer

        if available_ram_gb() < self._min_free:
            raise MemoryError("not enough free RAM for the NLI model")
        tok = Tokenizer.from_file(str(self._dir / "tokenizer.json"))
        tok.enable_truncation(max_length=self._max)
        tok.enable_padding()
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 4
        self._session = ort.InferenceSession(
            str(self._dir / self._file), opts, providers=["CPUExecutionProvider"]
        )
        cfg = json.loads((self._dir / "config.json").read_text(encoding="utf-8"))
        id2label = {int(k): v.lower() for k, v in cfg["id2label"].items()}
        # map model output columns -> (contradiction, entailment, neutral)
        inv = {v: k for k, v in id2label.items()}
        self._order = (inv["contradiction"], inv["entailment"], inv["neutral"])
        self._tok = tok

    def score(self, pairs: list[tuple[str, str]]) -> list[NliScore]:
        """(premise = source text, hypothesis = claim) -> probabilities."""
        if not pairs:
            return []
        with self._lock:
            if self._session is None:
                self._load()
            tok, sess = self._tok, self._session
            enc = tok.encode_batch(pairs)
            feeds = {
                "input_ids": np.array([e.ids for e in enc], dtype=np.int64),
                "attention_mask": np.array([e.attention_mask for e in enc], dtype=np.int64),
            }
            names = {i.name for i in sess.get_inputs()}
            if "token_type_ids" in names:
                feeds["token_type_ids"] = np.array([e.type_ids for e in enc], dtype=np.int64)
            logits = sess.run(None, {k: v for k, v in feeds.items() if k in names})[0]
        z = np.exp(logits - logits.max(axis=1, keepdims=True))
        p = z / z.sum(axis=1, keepdims=True)
        c, e, n = self._order
        return [NliScore(float(r[c]), float(r[e]), float(r[n])) for r in p]

    def unload(self) -> None:
        with self._lock:
            self._session, self._tok = None, None
