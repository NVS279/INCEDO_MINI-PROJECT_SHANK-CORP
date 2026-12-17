"""Advisory domain classifier (Phase 6): which department does this text read like?

Deterministic keyword scoring over `data/domain_vocabulary.yaml` (no model: one heavy model at a
time, and a reviewable rule is easier to audit than a score). It is ADVISORY ONLY:
  * it never grants, widens or narrows access, and never sets the owner;
  * a confident mismatch with the declared owner quarantines the draft for cross-department
    review (the "disguised Services -> Finance" case);
  * a weak signal is "ambiguous": normal review by the declared owner, with the note shown.
Human approval is always required and is independent of the score.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from shank_assistant.core.config import PROJECT_ROOT

VOCAB_PATH = PROJECT_ROOT / "data" / "domain_vocabulary.yaml"
MIN_HITS = 6  # fewer matched terms than this -> ambiguous (no claim)
MIN_SHARE = 0.45  # predicted department's share of all hits
MIN_MARGIN = 2.0  # predicted / declared hit ratio needed to call a mismatch


@dataclass(frozen=True)
class DomainVerdict:
    predicted: str | None
    share: float
    hits: dict[str, int]
    status: str  # match | mismatch | ambiguous

    def note(self) -> str:
        if self.status == "mismatch":
            return f"content reads like {self.predicted} ({self.share:.0%} of domain terms)"
        if self.status == "ambiguous":
            return "domain signal weak; declared owner reviews as usual"
        return "content consistent with declared owner"


class DomainClassifier:
    def __init__(self, path: Path = VOCAB_PATH) -> None:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))["departments"]
        self._rx = {
            dept: re.compile(
                r"\b(?:"
                + "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
                + r")\b",
                re.IGNORECASE,
            )
            for dept, terms in data.items()
        }

    def classify(
        self, text: str, declared_owner: str, co_owners: tuple[str, ...] = ()
    ) -> DomainVerdict:
        sample = text[:60_000]  # bounded work on large uploads
        hits = {d: len(rx.findall(sample)) for d, rx in self._rx.items()}
        total = sum(hits.values())
        if total < MIN_HITS:
            return DomainVerdict(None, 0.0, hits, "ambiguous")
        top = max(hits, key=lambda d: hits[d])
        share = hits[top] / total
        if top == declared_owner or top in co_owners:
            return DomainVerdict(top, share, hits, "match")
        declared = max(hits.get(d, 0) for d in (declared_owner, *co_owners))
        if share >= MIN_SHARE and hits[top] >= MIN_MARGIN * max(declared, 1):
            return DomainVerdict(top, share, hits, "mismatch")
        return DomainVerdict(top, share, hits, "ambiguous")
