"""Local attachment store (stdlib SQLite, `var/attachments.sqlite`).

Every read is keyed by (owner, conversation_id): there is no lookup by content hash alone, so
identical bytes uploaded by two users are two independent rows and never grant access to each
other. Deletion removes the row and its chunks; answers that cited it are then withdrawn by the
history re-authorization (ConversationStore) because `exists` turns false.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS attachments (
  att_id TEXT PRIMARY KEY, owner TEXT NOT NULL, conversation_id TEXT NOT NULL,
  filename TEXT NOT NULL, ext TEXT NOT NULL, sha256 TEXT NOT NULL, size_bytes INTEGER NOT NULL,
  status TEXT NOT NULL, reason TEXT NOT NULL, created REAL NOT NULL, text TEXT NOT NULL,
  page_count INTEGER, ocr_used INTEGER NOT NULL, ocr_conf REAL, low_tokens TEXT NOT NULL,
  process_ms REAL NOT NULL, chunks INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS att_owner_conv ON attachments(owner, conversation_id);
CREATE TABLE IF NOT EXISTS att_chunks (
  att_id TEXT NOT NULL, ordinal INTEGER NOT NULL, chunk TEXT NOT NULL, vector TEXT NOT NULL,
  PRIMARY KEY (att_id, ordinal)
);
"""


@dataclass(frozen=True)
class AttachmentRow:
    att_id: str
    owner: str
    conversation_id: str
    filename: str
    ext: str
    sha256: str
    size_bytes: int
    status: str  # ready | rejected
    reason: str
    created: float
    text: str
    page_count: int | None
    ocr_used: bool
    ocr_conf: float | None
    low_tokens: tuple[str, ...]
    process_ms: float
    chunks: int


class AttachmentStore:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript(SCHEMA)

    def add(self, row: AttachmentRow, chunks: list[tuple[dict[str, Any], list[float]]]) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO attachments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (row.att_id, row.owner, row.conversation_id, row.filename, row.ext, row.sha256,
                 row.size_bytes, row.status, row.reason, row.created, row.text, row.page_count,
                 int(row.ocr_used), row.ocr_conf, json.dumps(list(row.low_tokens)),
                 row.process_ms, row.chunks),
            )  # fmt: skip
            self._db.executemany(
                "INSERT INTO att_chunks VALUES (?,?,?,?)",
                [(row.att_id, i, json.dumps(c), json.dumps(v)) for i, (c, v) in enumerate(chunks)],
            )

    def _rows(self, where: str, args: tuple[Any, ...]) -> list[AttachmentRow]:
        with self._lock:
            sql = f"SELECT * FROM attachments WHERE {where} ORDER BY created"  # noqa: S608 - fixed clauses, bound values
            cur = self._db.execute(sql, args)
            raw = cur.fetchall()
        return [_row(r) for r in raw]

    def list_for(self, owner: str, cid: str) -> list[AttachmentRow]:
        return self._rows("owner=? AND conversation_id=?", (owner, cid))

    def get(self, owner: str, att_id: str) -> AttachmentRow | None:
        rows = self._rows("owner=? AND att_id=?", (owner, att_id))
        return rows[0] if rows else None

    def find_ready(self, owner: str, cid: str, sha256: str) -> AttachmentRow | None:
        """Re-use within the SAME owner and conversation only (process-once, never cross-user)."""
        rows = self._rows(
            "owner=? AND conversation_id=? AND sha256=? AND status='ready'", (owner, cid, sha256)
        )
        return rows[0] if rows else None

    def chunks(self, att_ids: list[str]) -> list[tuple[str, dict[str, Any], list[float]]]:
        if not att_ids:
            return []
        marks = ",".join("?" for _ in att_ids)
        with self._lock:
            raw = self._db.execute(
                f"SELECT att_id, chunk, vector FROM att_chunks WHERE att_id IN ({marks}) "  # noqa: S608
                "ORDER BY att_id, ordinal",
                tuple(att_ids),
            ).fetchall()
        return [(a, json.loads(c), json.loads(v)) for a, c, v in raw]

    def delete(self, owner: str, att_id: str) -> bool:
        with self._lock, self._db:
            n = self._db.execute(
                "DELETE FROM attachments WHERE owner=? AND att_id=?", (owner, att_id)
            ).rowcount
            self._db.execute("DELETE FROM att_chunks WHERE att_id=?", (att_id,))
        return n > 0

    def delete_conversation(self, owner: str, cid: str) -> int:
        ids = [r.att_id for r in self.list_for(owner, cid)]
        return sum(self.delete(owner, a) for a in ids)

    def purge_older_than(self, cutoff: float) -> int:
        with self._lock:
            old = self._db.execute(
                "SELECT owner, att_id FROM attachments WHERE created < ?", (cutoff,)
            ).fetchall()
        return sum(self.delete(o, a) for o, a in old)

    def close(self) -> None:
        with self._lock:
            self._db.close()


def _row(r: tuple[Any, ...]) -> AttachmentRow:
    return AttachmentRow(
        att_id=r[0], owner=r[1], conversation_id=r[2], filename=r[3], ext=r[4], sha256=r[5],
        size_bytes=r[6], status=r[7], reason=r[8], created=r[9], text=r[10], page_count=r[11],
        ocr_used=bool(r[12]), ocr_conf=r[13], low_tokens=tuple(json.loads(r[14])),
        process_ms=r[15], chunks=r[16],
    )  # fmt: skip


def now() -> float:
    return time.time()
