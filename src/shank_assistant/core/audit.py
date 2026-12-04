"""Append-only audit log with a SHA-256 hash chain (baseline; Phase 6 adds protected checkpoints).

Each event stores `hash = sha256(prev_hash + canonical_json(event))`. Editing or deleting a past
row breaks every later hash, which `verify_chain` detects. This is tamper-*evident*, not
tamper-proof: someone with write access could rewrite the whole chain (limitation documented).

Only masked metadata is logged: actor ID, action, target ID, outcome and small detail fields.
Never raw question text, document content, tokens or secrets.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy import Engine

from shank_assistant.core.request_context import current_request_id

GENESIS = "0" * 64


def utc_now() -> str:
    """Current UTC time, ISO-8601 to the second (storage is always UTC)."""
    return datetime.now(UTC).isoformat(timespec="seconds")


_events = sa.table(
    "audit_events",
    sa.column("id", sa.Integer),
    sa.column("at_utc", sa.String),
    sa.column("request_id", sa.String),
    sa.column("actor", sa.String),
    sa.column("action", sa.String),
    sa.column("target", sa.String),
    sa.column("outcome", sa.String),
    sa.column("detail", sa.Text),
    sa.column("prev_hash", sa.String),
    sa.column("hash", sa.String),
)


def _digest(prev_hash: str, body: dict[str, Any]) -> str:
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256((prev_hash + canonical).encode("utf-8")).hexdigest()


class AuditLog:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def record(
        self,
        actor: str,
        action: str,
        outcome: str,
        target: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> str:
        body = {
            "at_utc": utc_now(),
            "request_id": current_request_id(),
            "actor": actor,
            "action": action,
            "target": target,
            "outcome": outcome,
            "detail": json.dumps(detail or {}, sort_keys=True),
        }
        with self._engine.begin() as conn:  # one transaction: read tail + append atomically
            row = conn.execute(
                sa.select(_events.c.hash).order_by(_events.c.id.desc()).limit(1)
            ).first()
            prev = GENESIS if row is None else str(row[0])
            digest = _digest(prev, body)
            conn.execute(_events.insert().values(**body, prev_hash=prev, hash=digest))
        return digest

    def verify_chain(self) -> tuple[bool, int]:
        """Return (intact, number_of_events)."""
        prev = GENESIS
        count = 0
        with self._engine.connect() as conn:
            rows = conn.execute(sa.select(_events).order_by(_events.c.id)).all()
        for r in rows:
            body = {
                k: getattr(r, k)
                for k in ("at_utc", "request_id", "actor", "action", "target", "outcome", "detail")
            }
            if r.prev_hash != prev or _digest(prev, body) != r.hash:
                return False, count
            prev = r.hash
            count += 1
        return True, count

    def events(self, action: str | None = None) -> list[dict[str, Any]]:
        q = sa.select(_events).order_by(_events.c.id)
        if action is not None:
            q = q.where(_events.c.action == action)
        with self._engine.connect() as conn:
            return [dict(r._mapping) for r in conn.execute(q).all()]
