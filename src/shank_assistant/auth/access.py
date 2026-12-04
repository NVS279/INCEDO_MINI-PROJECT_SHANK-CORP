"""Deterministic read authorization (deny by default; explicit deny wins).

One rule, used in two places so they cannot drift apart:
  * `qdrant_read_filter` turns it into a vector-store payload filter, so unauthorized chunks are
    never even scored (filter-before-retrieval, not post-filtering);
  * `can_read` re-checks every hit against the authoritative SQLite catalog row afterwards
    (defense in depth: a stale or wrong payload still cannot leak).

A document is readable iff it is published, its classification is known, the user holds at least
one of its read principals and none of its deny principals.
"""

from __future__ import annotations

from typing import Any

from shank_assistant.auth.identity import UserContext
from shank_assistant.core.classification import Classification
from shank_assistant.indexing.catalog import DocumentRecord

READABLE_LIFECYCLE = "published"


def can_read(user: UserContext, doc: DocumentRecord) -> bool:
    if doc.lifecycle != READABLE_LIFECYCLE:
        return False
    if Classification.parse(doc.classification) == Classification.UNKNOWN:
        return False  # unknown classification is quarantined, never served
    if user.principals.intersection(doc.deny_principals):
        return False
    return bool(user.principals.intersection(doc.read_principals))


def qdrant_read_filter(user: UserContext) -> dict[str, Any]:
    """Payload filter (as a plain dict for `models.Filter.model_validate`)."""
    principals = sorted(user.principals)
    return {
        "must": [
            {"key": "lifecycle", "match": {"value": READABLE_LIFECYCLE}},
            {"key": "read_principals", "match": {"any": principals}},
        ],
        "must_not": [
            {"key": "deny_principals", "match": {"any": principals}},
            {"key": "classification", "match": {"value": "unknown"}},
        ],
    }
