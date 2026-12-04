"""Test-wide safety net: no test may open a non-loopback network connection.

This makes "offline by default" a property of the whole suite, not just of individual tests.
Tests marked `live_provider` would need to opt out explicitly (none exist in Phase 0).
"""

from __future__ import annotations

import socket
from collections.abc import Iterator
from typing import Any

import pytest

from shank_assistant.core.config import Settings, load_settings

_LOOPBACK = {"127.0.0.1", "::1", "localhost"}
_real_connect = socket.socket.connect


def _guarded_connect(self: socket.socket, address: Any) -> Any:
    host = address[0] if isinstance(address, tuple) else address
    if host not in _LOOPBACK:
        raise RuntimeError(f"network access blocked in tests: {host}")
    return _real_connect(self, address)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> Iterator[None]:
    if request.node.get_closest_marker("live_provider") is None:
        monkeypatch.setattr(socket.socket, "connect", _guarded_connect)
    yield


@pytest.fixture
def offline_settings() -> Settings:
    return load_settings("offline")


@pytest.fixture
def hosted_settings() -> Settings:
    """Hypothetical post-Phase-6 settings with one eligible provider (tests only)."""
    return load_settings(
        "offline",
        overrides={
            "mode": "hosted",
            "security_gate": {"hosted_approved": True},
            "providers": {
                "gemini": {"enabled": True, "eligibility": "eligible", "model": "test-model"}
            },
        },
    )
