"""LOCAL DEVELOPMENT identities (Phase 4 only; Phase 6 replaces this with real login).

This is *not* authentication: anyone at the keyboard of this machine may pick a synthetic persona.
It exists so the UI can be exercised as different employees before Phase 6. Guard rails:
  * refused at start-up unless the API is bound to a loopback host (never exposed);
  * the persona must be in the configured allow-list (no arbitrary employee IDs);
  * the browser only holds a random opaque token (httpOnly, SameSite=Strict); the server maps it
    to an employee ID and re-resolves that identity from the directory on EVERY request, so a
    deactivated employee or expired role grant takes effect immediately;
  * all authorization still happens server-side in retrieval/citation/history code.
"""

from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
COOKIE = "shank_dev_session"


@dataclass
class _Session:
    employee_id: str
    expires_at: float


class DevSessions:
    def __init__(self, ttl_min: int) -> None:
        self._ttl = ttl_min * 60
        self._by_token: dict[str, _Session] = {}
        self._lock = threading.Lock()

    def create(self, employee_id: str) -> str:
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._purge()
            self._by_token[token] = _Session(employee_id, time.monotonic() + self._ttl)
        return token

    def employee_for(self, token: str | None) -> str | None:
        if not token:
            return None
        with self._lock:
            s = self._by_token.get(token)
            if s is None or s.expires_at < time.monotonic():
                self._by_token.pop(token, None)
                return None
            return s.employee_id

    def revoke(self, token: str | None) -> None:
        if token:
            with self._lock:
                self._by_token.pop(token, None)

    def _purge(self) -> None:
        now = time.monotonic()
        for k in [k for k, s in self._by_token.items() if s.expires_at < now]:
            del self._by_token[k]
