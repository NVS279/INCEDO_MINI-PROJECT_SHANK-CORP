"""Low-confidence OCR numbers (Phase 8 bounded fix; data from `scripts/ocr_confidence.py`).

A claim whose number is supported ONLY by a token Tesseract read with low confidence on the cited
scanned line is dropped (e.g. "165minutes" for "15 minutes"). Digits must still match exactly
elsewhere - no fuzzy matching ever accepts a changed number. A number read with HIGH confidence is
not thereby proven correct: it only passes on to the normal checks (quote, line, unit, NLI).

The token list is keyed by the document's sha256: if a scan changed since the list was built, its
entry is ignored and `stale` reports it (re-run the script; the answer label is unchanged because
the normal checks still run).
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from shank_assistant.generation.verification import VerifiedCitation, cited_line, numbers_in


class OcrLowConf:
    def __init__(self, path: Path) -> None:
        self.data: dict[str, dict[str, object]] = {}
        if path.is_file():
            self.data = json.loads(path.read_text(encoding="utf-8"))
        self.stale: set[str] = set()

    @classmethod
    def merged(cls, base: OcrLowConf | None, extra: dict[str, dict[str, object]]) -> OcrLowConf:
        """A per-request copy with extra entries (P10: attachment OCR tokens). The shared
        instance is never mutated, so one user's attachment never affects another request."""
        out = cls.__new__(cls)
        out.data = {**(base.data if base is not None else {}), **extra}
        out.stale = set()
        return out

    def available(self) -> bool:
        return bool(self.data)

    def _low_tokens(self, vc: VerifiedCitation) -> list[str]:
        doc = vc.evidence.doc
        entry = self.data.get(doc.doc_id)
        if entry is None:
            return []
        if entry.get("sha256") != doc.sha256:
            self.stale.add(doc.doc_id)
            return []
        tokens: list[list[object]] = entry.get("tokens", [])  # type: ignore[assignment]
        return [str(t[0]) for t in tokens]

    def problem(
        self,
        claim_text: str,
        citations: list[VerifiedCitation],
        allowed: frozenset[str] = frozenset(),
    ) -> str | None:
        """`allowed`: numbers the claim may use without source support (question/context)."""
        high: set[str] = set()
        low: set[str] = set()
        for vc in citations:
            words = cited_line(vc).split()
            lows = Counter(t for t in self._low_tokens(vc) if t in words)
            kept: list[str] = []
            for w in words:
                if lows.get(w, 0) > 0:
                    lows[w] -= 1
                    low |= numbers_in(w)
                else:
                    kept.append(w)
            high |= numbers_in(" ".join(kept))
        risky = (numbers_in(claim_text) & low) - high - allowed
        return "low_ocr_confidence_number" if risky else None
