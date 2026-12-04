from __future__ import annotations

import pytest

from shank_assistant.core.config import load_settings
from shank_assistant.core.errors import ConfigError


def test_offline_default_loads_with_all_hosted_disabled() -> None:
    s = load_settings("offline")
    assert s.mode == "offline"
    assert not s.security_gate.hosted_approved
    assert all(not p.enabled for p in s.providers.values() if p.kind == "hosted")
    assert all(p.eligibility == "pending_phase6" for n, p in s.providers.items() if n != "ollama")


def test_unknown_key_is_rejected() -> None:
    with pytest.raises(ConfigError):
        load_settings("offline", overrides={"resources": {"min_free_ram_gbb": 1}})


def test_hosted_mode_blocked_before_security_gate() -> None:
    with pytest.raises(ConfigError, match="Phase 6"):
        load_settings("offline", overrides={"mode": "hosted"})


def test_hosted_provider_cannot_be_enabled_without_eligibility() -> None:
    with pytest.raises(ConfigError, match="eligibility"):
        load_settings("offline", overrides={"providers": {"groq": {"enabled": True}}})


@pytest.mark.parametrize("bad", ["../base", "a/b", "x;y"])
def test_profile_name_is_sanitised(bad: str) -> None:
    with pytest.raises(ConfigError):
        load_settings(bad)


def test_low_memory_profile_overrides_reserve() -> None:
    assert load_settings("low_memory").resources.min_free_ram_gb == 1.5


def test_secrets_never_in_yaml() -> None:
    from shank_assistant.core.config import CONFIG_DIR

    text = "".join(p.read_text(encoding="utf-8") for p in CONFIG_DIR.rglob("*.yaml")).lower()
    assert "api_key" not in text
