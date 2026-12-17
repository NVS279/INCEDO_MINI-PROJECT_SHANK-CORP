"""Server-side sessions and login throttling (Phase 6).

Sessions: the browser holds a random 256-bit token in an httpOnly, SameSite=Strict cookie; the
database stores only SHA-256(token). A session ends at the FIRST of: idle timeout, absolute
lifetime, logout, admin/user "sign out everywhere", account disable, or the employee leaving the
directory (identity is re-resolved on every request by the API). Login always issues a new token
(no session fixation).

Throttle: failures are counted per account AND per client address within a window; reaching the
limit locks that key for `lockout_min`. Keys are hashed (no raw IDs/IPs at rest). Successful
login clears only the account key, so a correct password from one address cannot unlock an
address that is spraying other accounts.
"""

from __future__ import annotations

import hashlib
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

import sqlalchemy as sa
from sqlalchemy import Engine

_S = sa.table(
    "auth_sessions",
    sa.column("token_hash"),
    sa.column("employee_id"),
    sa.column("created_at"),
    sa.column("last_seen"),
    sa.column("expires_at"),
    sa.column("revoked"),
)
_TH = sa.table(
    "auth_throttle",
    sa.column("key"),
    sa.column("failures"),
    sa.column("window_start"),
    sa.column("locked_until"),
)
TOUCH_EVERY_S = 30.0  # sliding idle window, without a DB write on every request


def _h(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class SessionStore:
    def __init__(
        self,
        engine: Engine,
        idle_min: int,
        absolute_min: int,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._e = engine
        self._idle = idle_min * 60
        self._abs = absolute_min * 60
        self._now = clock

    def create(self, employee_id: str) -> str:
        token = secrets.token_urlsafe(32)
        now = self._now()
        with self._e.begin() as c:
            c.execute(
                sa.insert(_S).values(
                    token_hash=_h(token),
                    employee_id=employee_id,
                    created_at=now,
                    last_seen=now,
                    expires_at=now + self._abs,
                    revoked=False,
                )
            )
            # housekeeping: expired/revoked rows are useless and only grow the table
            c.execute(sa.delete(_S).where((_S.c.expires_at < now) | (_S.c.revoked == sa.true())))
        return token

    def employee_for(self, token: str | None) -> str | None:
        if not token or len(token) > 128:
            return None
        th = _h(token)
        now = self._now()
        with self._e.connect() as c:
            row = c.execute(
                sa.select(_S.c.employee_id, _S.c.last_seen, _S.c.expires_at, _S.c.revoked).where(
                    _S.c.token_hash == th
                )
            ).first()
        if row is None or row.revoked or now >= row.expires_at or now - row.last_seen > self._idle:
            return None
        if now - row.last_seen > TOUCH_EVERY_S:
            with self._e.begin() as c:
                c.execute(sa.update(_S).where(_S.c.token_hash == th).values(last_seen=now))
        return str(row.employee_id)

    def revoke(self, token: str | None) -> None:
        if token:
            with self._e.begin() as c:
                c.execute(sa.update(_S).where(_S.c.token_hash == _h(token)).values(revoked=True))

    def revoke_all(self, employee_id: str) -> int:
        with self._e.begin() as c:
            res = c.execute(
                sa.update(_S)
                .where((_S.c.employee_id == employee_id) & (_S.c.revoked == sa.false()))
                .values(revoked=True)
            )
        return int(res.rowcount or 0)

    def active_count(self, employee_id: str) -> int:
        now = self._now()
        with self._e.connect() as c:
            return int(
                c.execute(
                    sa.select(sa.func.count())
                    .select_from(_S)
                    .where(
                        (_S.c.employee_id == employee_id)
                        & (_S.c.revoked == sa.false())
                        & (_S.c.expires_at > now)
                    )
                ).scalar_one()
            )


@dataclass(frozen=True)
class ThrottleRule:
    max_failures: int
    window_s: float
    lockout_s: float


class LoginThrottle:
    def __init__(
        self,
        engine: Engine,
        account: ThrottleRule,
        address: ThrottleRule,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._e = engine
        self._rules = {"acct": account, "ip": address}
        self._now = clock

    @staticmethod
    def key(kind: str, value: str) -> str:
        return f"{kind}:{_h(value.lower())[:40]}"

    def locked(self, *keys: str) -> bool:
        now = self._now()
        with self._e.connect() as c:
            rows = c.execute(sa.select(_TH.c.locked_until).where(_TH.c.key.in_(keys))).all()
        return any(r[0] > now for r in rows)

    def fail(self, *keys: str) -> None:
        now = self._now()
        with self._e.begin() as c:
            for k in keys:
                rule = self._rules[k.split(":", 1)[0]]
                row = c.execute(
                    sa.select(_TH.c.failures, _TH.c.window_start).where(_TH.c.key == k)
                ).first()
                if row is None or now - row.window_start > rule.window_s:
                    failures, start = 1, now
                else:
                    failures, start = row.failures + 1, row.window_start
                locked = now + rule.lockout_s if failures >= rule.max_failures else 0.0
                c.execute(sa.delete(_TH).where(_TH.c.key == k))
                c.execute(
                    sa.insert(_TH).values(
                        key=k, failures=failures, window_start=start, locked_until=locked
                    )
                )

    def clear(self, key: str) -> None:
        with self._e.begin() as c:
            c.execute(sa.delete(_TH).where(_TH.c.key == key))
