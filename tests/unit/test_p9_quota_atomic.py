"""P9 closing pass: atomic quota reservation under concurrency (no network, temp SQLite)."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa

from shank_assistant.generation.quota import Limits, QuotaExceeded, QuotaTracker


@pytest.fixture
def q(tmp_path: Path) -> Iterator[QuotaTracker]:
    eng = sa.create_engine(f"sqlite:///{tmp_path / 'q.sqlite'}")
    with eng.begin() as c:
        c.exec_driver_sql(
            "CREATE TABLE provider_usage (provider TEXT, period TEXT, requests INT DEFAULT 0,"
            " tokens INT DEFAULT 0, PRIMARY KEY (provider, period))"
        )
    yield QuotaTracker(eng, clock=lambda: 1_800_000_000.0)
    eng.dispose()


def _race(q: QuotaTracker, limits: Limits, n: int, est: int) -> int:
    ok, gate = [], threading.Barrier(n, timeout=10)

    def one() -> None:
        gate.wait()
        try:
            q.reserve("groq", limits, est)
            ok.append(1)
        except QuotaExceeded:
            pass

    ts = [threading.Thread(target=one) for _ in range(n)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(10)
    return len(ok)


def test_concurrent_requests_cannot_exceed_request_budget(q: QuotaTracker) -> None:
    # each reservation holds a call + its one retry (2 requests): 5/day allows exactly 2
    assert _race(q, Limits(rpm=100, rpd=5), 20, 10) == 2
    assert q.usage("groq")["rpd"] == 4  # refused reservations left nothing behind


def test_concurrent_requests_cannot_exceed_token_budget(q: QuotaTracker) -> None:
    assert _race(q, Limits(rpm=100, rpd=100, tpm=0, tpd=1000), 16, 300) == 3
    assert q.usage("groq")["tpd"] == 900


def test_settle_reconciles_actual_usage_and_frees_budget(q: QuotaTracker) -> None:
    lim = Limits(rpm=100, rpd=100, tpd=1000)
    r = q.reserve("groq", lim, 900)
    with pytest.raises(QuotaExceeded):
        q.reserve("groq", lim, 200)
    q.settle(r, requests=1, tokens=150)  # one attempt, 150 real tokens
    assert q.usage("groq") == {"rpm": 1, "tpm": 150, "rpd": 1, "tpd": 150}
    q.reserve("groq", lim, 200)  # budget released by reconciliation


@pytest.mark.parametrize("tokens", [None])  # failed or cancelled: usage unknown
def test_failed_or_cancelled_call_keeps_the_estimate(q: QuotaTracker, tokens: None) -> None:
    r = q.reserve("groq", Limits(rpm=100, rpd=100), 700)
    q.settle(r, requests=2, tokens=tokens)
    assert q.usage("groq")["tpd"] == 700 and q.usage("groq")["rpd"] == 2


def test_rate_limited_call_counts_requests_not_tokens(q: QuotaTracker) -> None:
    r = q.reserve("groq", Limits(rpm=100, rpd=100), 700)
    q.settle(r, requests=2, tokens=0)
    assert q.usage("groq") == {"rpm": 2, "tpm": 0, "rpd": 2, "tpd": 0}
