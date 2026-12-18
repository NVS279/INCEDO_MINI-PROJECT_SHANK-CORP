"""Free-tier quota guard and circuit breaker (Phase 6, zero-cost).

Counts are persisted (`provider_usage`, per minute and per UTC day) so limits survive restarts.
Limits come from config and are set BELOW the providers' documented free limits. A request is
refused BEFORE it is sent if it would exceed any limit (estimated tokens included); the caller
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

    def check(self, provider: str, limits: Limits, est_tokens: int) -> None:
        u = self.usage(provider)
        # +2: a call may be retried once, and both attempts count against the provider quota
        if u["rpm"] + 2 > limits.rpm or u["rpd"] + 2 > limits.rpd:
            raise QuotaExceeded(f"{provider}: request quota reached")
        if limits.tpm and u["tpm"] + est_tokens > limits.tpm:
            raise QuotaExceeded(f"{provider}: per-minute token quota reached")
        if limits.tpd and u["tpd"] + est_tokens > limits.tpd:
            raise QuotaExceeded(f"{provider}: daily token quota reached")

    def record(
        self, provider: str, tokens: int, limits: Limits | None = None, requests: int = 1
    ) -> None:
        minute, day = self._periods()
        with self._lock, self._e.begin() as c:
            for period in (minute, day):
                row = c.execute(
                    sa.select(_U.c.requests, _U.c.tokens).where(
                        (_U.c.provider == provider) & (_U.c.period == period)
                    )
                ).first()
                req, tok = (row[0], row[1]) if row else (0, 0)
                c.execute(
                    sa.delete(_U).where((_U.c.provider == provider) & (_U.c.period == period))
                )
                c.execute(
                    sa.insert(_U).values(
                        provider=provider,
                        period=period,
                        requests=req + max(1, requests),
                        tokens=tok + max(0, tokens),
                    )
                )
        if limits is not None:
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
