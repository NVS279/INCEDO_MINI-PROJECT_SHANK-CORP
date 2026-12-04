"""Data classification levels and propagation.

Classification describes *sensitivity*, independent of who may read (ACL). It decides
where data may travel (egress). Derived data inherits the strongest input classification.
`UNKNOWN` ranks highest so unlabelled data is always treated as most restrictive (local-only).
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import IntEnum


class Classification(IntEnum):
    PUBLIC = 0
    INTERNAL = 1
    CONFIDENTIAL = 2
    RESTRICTED = 3
    UNKNOWN = 4

    @classmethod
    def parse(cls, value: str) -> Classification:
        try:
            return cls[value.strip().upper()]
        except KeyError:
            # Unrecognised labels fail closed.
            return cls.UNKNOWN


def strongest(levels: Iterable[Classification]) -> Classification:
    """Strongest classification of all inputs; empty input is UNKNOWN (fail closed)."""
    items = list(levels)
    return max(items) if items else Classification.UNKNOWN
