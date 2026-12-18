"""Free-tier quota guard and circuit breaker (Phase 6, zero-cost).

Counts are persisted (`provider_usage`, per minute and per UTC day) so limits survive restarts.
Limits come from config and are set BELOW the providers' documented free limits. A request is
refused BEFORE it is sent if it would exceed any limit (estimated tokens included; P9: atomic
`reserve` then `settle` to actual use); the caller
then falls back to another eligible free provider or to local Ollama. At >= 80 % of a daily
limit a warning is audited once per provider per day.

Day boundaries are UTC; Gemini resets at midnight Pacific, so UTC counting is conservative for
part of the day only — the configured daily limits therefore keep a margin (see model registry).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import sqlalchemy as sa
from sqlalchemy import Engine

from shank_assistant.core.audit import AuditLog

_U = sa.table(
    "provider_usage",
    sa.column("provider"),
    sa.column("period"),
    sa.column("requests"),
    sa.column("tokens"),
)
WARN_AT = 0.8


@dataclass(frozen=True)
class Limits:
    rpm: int
    rpd: int
    tpm: int = 0  # 0 = not limited by tokens
    tpd: int = 0


class QuotaExceeded(Exception):
    pass


@dataclass(frozen=True)
class Reservation:
    """Requests/tokens already counted for one hosted call (P9 closing pass). Settled later
    against actual usage in the SAME minute/day buckets it was taken from."""

    provider: str
    minute: str
    day: str
    requests: int
    tokens: int


class QuotaTracker:
    def __init__(
        self, engine: Engine, audit: AuditLog | None = None, clock: Callable[[], float] = time.time
    ) -> None:
        self._e, self._audit, self._now = engine, audit, clock
        self._lock = threading.Lock()
        self._warned: set[tuple[str, str]] = set()

    def _periods(self) -> tuple[str, str]:
        t = datetime.fromtimestamp(self._now(), tz=UTC)
        return f"m:{t:%Y-%m-%dT%H:%M}", f"d:{t:%Y-%m-%d}"

    def usage(self, provider: str) -> dict[str, int]:
        minute, day = self._periods()
        out = {"rpm": 0, "tpm": 0, "rpd": 0, "tpd": 0}
        with self._e.connect() as c:
            rows = c.execute(
                sa.select(_U.c.period, _U.c.requests, _U.c.tokens).where(
                    (_U.c.provider == provider) & _U.c.period.in_([minute, day])
                )
            ).all()
        for period, req, tok in rows:
            if period == minute:
                out["rpm"], out["tpm"] = req, tok
            else:
                out["rpd"], out["tpd"] = req, tok
        return out

    # One lock for every tracker in this process; SQLite's write lock serialises processes.
    _reserve_lock = threading.Lock()

    def reserve(
        self, provider: str, limits: Limits, est_tokens: int, max_requests: int = 2
    ) -> Reservation:
        """Atomically count `max_requests` (a call plus its one bounded retry) and the estimated
        tokens BEFORE sending, or raise QuotaExceeded. Increment-then-verify inside one write
        transaction: a concurrent reserver (thread or process) blocks on the write lock, so
        simultaneous requests can never both pass the last unit of budget."""
        minute, day = self._periods()
        est = max(0, est_tokens)
        with self._reserve_lock, self._e.begin() as c:
            totals = {}
            for period in (minute, day):
                totals[period] = self._bump(c, provider, period, max_requests, est)
            (rpm, tpm), (rpd, tpd) = totals[minute], totals[day]
            over = (
                rpm > limits.rpm
                or rpd > limits.rpd
                or (limits.tpm and tpm > limits.tpm)
                or (limits.tpd and tpd > limits.tpd)
            )
            if over:
                c.rollback()  # nothing reserved
                raise QuotaExceeded(f"{provider}: quota reached")
        return Reservation(provider, minute, day, max_requests, est)

    def settle(
        self, r: Reservation, requests: int, tokens: int | None, limits: Limits | None = None
    ) -> None:
        """Replace the reservation by what was actually used. `tokens=None` (unknown: failed or
        cancelled call) keeps the full estimate — conservative. Requests are never below 1."""
        d_req = max(1, requests) - r.requests
        d_tok = (r.tokens if tokens is None else max(0, tokens)) - r.tokens
        if d_req or d_tok:
            with self._reserve_lock, self._e.begin() as c:
                for period in (r.minute, r.day):
                    self._bump(c, r.provider, period, d_req, d_tok)
        if limits is not None:
            self._warn(r.provider, limits, r.day)

    @staticmethod
    def _bump(
        c: sa.Connection, provider: str, period: str, d_req: int, d_tok: int
    ) -> tuple[int, int]:
        row = c.execute(
            sa.select(_U.c.requests, _U.c.tokens).where(
                (_U.c.provider == provider) & (_U.c.period == period)
            )
        ).first()
        req, tok = (int(row[0]), int(row[1])) if row else (0, 0)
        req, tok = max(0, req + d_req), max(0, tok + d_tok)
        if row:
            c.execute(
                sa.update(_U)
                .where((_U.c.provider == provider) & (_U.c.period == period))
                .values(requests=req, tokens=tok)
            )
        else:
            c.execute(
                sa.insert(_U).values(provider=provider, period=period, requests=req, tokens=tok)
            )
        return req, tok

    def _warn(self, provider: str, limits: Limits, day: str) -> None:
        u = self.usage(provider)
        # +1: one request is always held back for a retry, so warn against usable capacity
        hot = u["rpd"] + 1 >= WARN_AT * limits.rpd or (
            limits.tpd and u["tpd"] >= WARN_AT * limits.tpd
        )
        if hot and (provider, day) not in self._warned:
            self._warned.add((provider, day))
            if self._audit is not None:
                self._audit.record(
                    "system",
                    "provider_quota_warning",
                    ">=80%",
                    provider,
                    {"rpd": u["rpd"], "tpd": u["tpd"]},
                )


class CircuitBreaker:
    """Open after `threshold` consecutive failures; half-open again after `cooldown_s`."""

    def __init__(
        self,
        threshold: int = 3,
        cooldown_s: float = 300.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._threshold, self._cooldown, self._now = threshold, cooldown_s, clock
        self._fail: dict[str, int] = {}
        self._open_until: dict[str, float] = {}

    def allow(self, provider: str) -> bool:
        return self._now() >= self._open_until.get(provider, 0.0)

    def success(self, provider: str) -> None:
        self._fail[provider] = 0

    def failure(self, provider: str, open_now: bool = False) -> None:
        n = self._fail.get(provider, 0) + 1
        self._fail[provider] = n
        if open_now or n >= self._threshold:
            self._open_until[provider] = self._now() + self._cooldown
            self._fail[provider] = 0

    def state(self, provider: str) -> dict[str, object]:
        """Dashboard view: open/closed, consecutive failures, seconds until half-open."""
        left = self._open_until.get(provider, 0.0) - self._now()
        return {"circuit": "open" if left > 0 else "closed",
                "consecutive_failures": self._fail.get(provider, 0),
                "reopens_in_s": round(max(0.0, left), 1)}  # fmt: skip
