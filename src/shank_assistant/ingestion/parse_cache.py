"""Content-addressed cache of parser output (before normalization).

Why: parsing is deterministic for a given file + parser version (+ OCR model/DPI for scans), but
OCR costs ~10 s per scanned page on this CPU. Chunker and embedder experiments, and production
re-chunking, re-use the cached blocks instead of re-running OCR.

Key = sha256(file bytes) + parser version + OCR settings. A changed file, parser or OCR model gives
a new key, so a stale parse can never be served. Quality gates (empty text, OCR confidence,
classification) still run on every ingestion; only the parse itself is cached. The cache holds
document text, so it lives under the git-ignored data dir with the same protection as the catalog.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path

from shank_assistant.ingestion.models import Block, ParsedDocument


class ParseCache:
    def __init__(self, root: Path, salt: str) -> None:
        self.root = root
        self._salt = salt  # OCR model revision + DPI: part of every key
        self.hits = 0
        self.misses = 0

    def _path(self, sha256: str, parser_version: str) -> Path:
        key = hashlib.sha256(f"{sha256}|{parser_version}|{self._salt}".encode()).hexdigest()
        return self.root / f"{key[:2]}" / f"{key}.json"

    def get(self, sha256: str, parser_version: str) -> ParsedDocument | None:
        p = self._path(sha256, parser_version)
        if not p.is_file():
            self.misses += 1
            return None
        raw = json.loads(p.read_text(encoding="utf-8"))
        self.hits += 1
        blocks = [
            Block(b["kind"], b["text"], tuple(b["section_path"]), b["locator"])
            for b in raw["blocks"]
        ]
        return ParsedDocument(
            raw["parser"],
            raw["parser_version"],
            blocks,
            raw["page_count"],
            list(raw["warnings"]),
            raw["ocr_used"],
            raw["ocr_mean_confidence"],
        )

    def put(self, sha256: str, parser_version: str, doc: ParsedDocument) -> None:
        p = self._path(sha256, parser_version)
        p.parent.mkdir(parents=True, exist_ok=True)
        data = asdict(doc)
        data.pop("text", None)
        for b in data["blocks"]:  # offsets are recomputed by normalize()
            b.pop("start", None)
            b.pop("end", None)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(p)  # atomic: a crash never leaves a half-written entry
