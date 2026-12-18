"""Owner-scoped conversation history (spec 02-C).

* Every query filters on owner_id, so another user's conversation ID behaves exactly like a
  non-existent one (no existence leak, no IDOR).
* Assistant messages store only what was shown: verified answer text and server-built citation
  records. On every read the cited documents are re-authorized for the *current* identity; if any
  is no longer readable (revoked, withdrawn, superseded out of scope, role expired) the whole
  answer is hidden — its claims came from that source, so showing the text would leak it.
* Expired conversations (retention_days) are deleted on access.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy import Engine

from shank_assistant.auth.access import can_read
from shank_assistant.auth.identity import UserContext
from shank_assistant.indexing.catalog import Catalog

WITHDRAWN_TEXT = (
    "This earlier answer is hidden because one or more of its sources is no longer available "
    "to you."
)
TITLE_CHARS = 60

_md = sa.MetaData()
conversations = sa.Table(
    "conversations",
    _md,
    sa.Column("conversation_id", sa.String(32), primary_key=True),
    sa.Column("owner_id", sa.String(32)),
    sa.Column("title", sa.Text),
    sa.Column("created_at", sa.String(32)),
    sa.Column("updated_at", sa.String(32)),
)
messages = sa.Table(
    "messages",
    _md,
    sa.Column("message_id", sa.String(32), primary_key=True),
    sa.Column("conversation_id", sa.String(32)),
    sa.Column("owner_id", sa.String(32)),
    sa.Column("role", sa.String(16)),
    sa.Column("text", sa.Text),
    sa.Column("status", sa.String(16)),
    sa.Column("payload", sa.Text),
    sa.Column("created_at", sa.String(32)),
)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


@dataclass
class StoredMessage:
    message_id: str
    role: str
    text: str
    status: str
    created_at: str
    payload: dict[str, Any] = field(default_factory=dict)


class ConversationStore:
    def __init__(
        self,
        engine: Engine,
        catalog: Catalog,
        retention_days: int,
        data_access: Callable[[UserContext], set[str]] | None = None,
    ) -> None:
        self.engine, self.catalog, self.retention = engine, catalog, retention_days
        # Phase 5: user -> datasets they may currently read (re-authorizes SQL citations).
        self.data_access = data_access
        # Phase 10: (owner, conversation, doc_id) -> attachment still exists in THIS chat.
        self.attachment_ok: Callable[[str, str, str], bool] | None = None

    # -- conversations -------------------------------------------------------------------------
    def create(self, owner: str, title: str = "New conversation") -> str:
        cid = uuid.uuid4().hex
        now = _now()
        with self.engine.begin() as cx:
            cx.execute(
                conversations.insert().values(
                    conversation_id=cid,
                    owner_id=owner,
                    title=title[:TITLE_CHARS],
                    created_at=now,
                    updated_at=now,
                )
            )
        return cid

    def list_for(self, owner: str) -> list[dict[str, str]]:
        self.purge_expired()
        with self.engine.connect() as cx:
            rows = cx.execute(
                sa.select(conversations)
                .where(conversations.c.owner_id == owner)
                .order_by(conversations.c.updated_at.desc())
            ).all()
        return [
            {"conversation_id": r.conversation_id, "title": r.title, "updated_at": r.updated_at}
            for r in rows
        ]

    def owns(self, owner: str, cid: str) -> bool:
        with self.engine.connect() as cx:
            return (
                cx.execute(
                    sa.select(conversations.c.conversation_id).where(
                        conversations.c.conversation_id == cid, conversations.c.owner_id == owner
                    )
                ).first()
                is not None
            )

    def delete(self, owner: str, cid: str) -> bool:
        with self.engine.begin() as cx:
            cx.execute(
                messages.delete().where(
                    messages.c.conversation_id == cid, messages.c.owner_id == owner
                )
            )
            n = cx.execute(
                conversations.delete().where(
                    conversations.c.conversation_id == cid, conversations.c.owner_id == owner
                )
            ).rowcount
        return bool(n)

    def purge_expired(self) -> int:
        cutoff = (datetime.now(UTC) - timedelta(days=self.retention)).isoformat(timespec="seconds")
        with self.engine.begin() as cx:
            old = [
                r.conversation_id
                for r in cx.execute(
                    sa.select(conversations.c.conversation_id).where(
                        conversations.c.updated_at < cutoff
                    )
                )
            ]
            if old:
                cx.execute(messages.delete().where(messages.c.conversation_id.in_(old)))
                cx.execute(conversations.delete().where(conversations.c.conversation_id.in_(old)))
        return len(old)

    # -- messages ------------------------------------------------------------------------------
    def add(
        self,
        owner: str,
        cid: str,
        role: str,
        text: str,
        status: str = "",
        payload: dict[str, Any] | None = None,
    ) -> StoredMessage:
        mid = uuid.uuid4().hex
        now = _now()
        with self.engine.begin() as cx:
            cx.execute(
                messages.insert().values(
                    message_id=mid,
                    conversation_id=cid,
                    owner_id=owner,
                    role=role,
                    text=text,
                    status=status,
                    payload=json.dumps(payload or {}),
                    created_at=now,
                )
            )
            upd: dict[str, str] = {"updated_at": now}
            if role == "user":
                first = cx.execute(
                    sa.select(sa.func.count())
                    .select_from(messages)
                    .where(messages.c.conversation_id == cid, messages.c.role == "user")
                ).scalar_one()
                if first == 1:
                    upd["title"] = text.strip().replace("\n", " ")[:TITLE_CHARS]
            cx.execute(
                conversations.update()
                .where(conversations.c.conversation_id == cid, conversations.c.owner_id == owner)
                .values(**upd)
            )
        return StoredMessage(mid, role, text, status, now, payload or {})

    def user_questions(self, owner: str, cid: str, limit: int) -> list[str]:
        """The same user's earlier questions in this conversation (oldest first)."""
        if limit <= 0:
            return []
        with self.engine.connect() as cx:
            rows = cx.execute(
                sa.select(messages.c.text)
                .where(
                    messages.c.conversation_id == cid,
                    messages.c.owner_id == owner,
                    messages.c.role == "user",
                )
                .order_by(messages.c.created_at.desc(), messages.c.message_id)
                .limit(limit)
            ).all()
        return [r.text for r in reversed(rows)]

    def get_message(self, user: UserContext, mid: str) -> StoredMessage | None:
        with self.engine.connect() as cx:
            r = cx.execute(
                sa.select(messages).where(
                    messages.c.message_id == mid, messages.c.owner_id == user.employee_id
                )
            ).first()
        return None if r is None else self._authorized(user, r)

    def messages_for(self, user: UserContext, cid: str) -> list[StoredMessage]:
        with self.engine.connect() as cx:
            rows = cx.execute(
                sa.select(messages)
                .where(messages.c.conversation_id == cid, messages.c.owner_id == user.employee_id)
                .order_by(messages.c.created_at, messages.c.role.desc())
            ).all()
        return [self._authorized(user, r) for r in rows]

    def _authorized(self, user: UserContext, r: Any) -> StoredMessage:
        payload: dict[str, Any] = json.loads(r.payload or "{}")
        msg = StoredMessage(r.message_id, r.role, r.text, r.status, r.created_at, payload)
        cited = {c["doc_id"] for c in payload.get("citations", [])}
        att = {d for d in cited if d.startswith("ATT-")}
        if att:  # deleted/expired attachment or another chat -> the answer is withdrawn
            ok = self.attachment_ok
            if ok is None or not all(ok(user.employee_id, r.conversation_id, d) for d in att):
                return StoredMessage(
                    r.message_id, r.role, WITHDRAWN_TEXT, "withdrawn", r.created_at, {}
                )
            cited -= att
        datasets = {d for c in payload.get("sql_citations", []) for d in c.get("datasets", [])}
        if datasets and (self.data_access is None or not datasets <= self.data_access(user)):
            return StoredMessage(
                r.message_id, r.role, WITHDRAWN_TEXT, "withdrawn", r.created_at, {}
            )
        if cited:
            docs = self.catalog.get_documents(cited)
            if set(docs) != cited or not all(can_read(user, d) for d in docs.values()):
                return StoredMessage(
                    r.message_id, r.role, WITHDRAWN_TEXT, "withdrawn", r.created_at, {}
                )
        return msg
