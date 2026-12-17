from __future__ import annotations

import pytest

from shank_assistant.core.config import load_settings
from shank_assistant.core.errors import ConfigError


def test_offline_default_loads_with_all_hosted_disabled() -> None:
    s = load_settings("offline")
    assert s.mode == "offline"
    assert not s.security_gate.hosted_approved
    assert all(not p.enabled for p in s.providers.values() if p.kind == "hosted")
    # Phase 6: verified free models are allowlisted with quota limits, but stay DISABLED offline
    hosted = [p for p in s.providers.values() if p.kind == "hosted"]
    assert all(p.models_allowed and p.model in p.models_allowed and p.rpd > 0 for p in hosted)


def test_unknown_key_is_rejected() -> None:
    with pytest.raises(ConfigError):
        load_settings("offline", overrides={"resources": {"min_free_ram_gbb": 1}})


def test_hosted_mode_blocked_before_security_gate() -> None:
    with pytest.raises(ConfigError, match="Phase 6"):
        load_settings("offline", overrides={"mode": "hosted"})


def test_hosted_provider_cannot_be_enabled_without_eligibility() -> None:
    with pytest.raises(ConfigError, match="eligibility"):
        load_settings(
            "offline",
            overrides={"providers": {"groq": {"enabled": True, "eligibility": "pending_phase6"}}},
        )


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


def test_hosted_profile_is_opt_in_and_offline_default_stays_offline() -> None:
    s = load_settings("hosted")
    assert s.mode == "hosted" and s.security_gate.hosted_approved
    # P7 order (ADR 0025): groq -> gemini -> local; OpenRouter screened unreliable, disabled
    assert [n for n, p in s.providers.items() if p.kind == "hosted" and p.enabled] == [
        "groq",
        "gemini",
    ]
    assert not s.providers["openrouter"].enabled
    assert s.providers["groq"].reasoning_effort == "low"
    assert s.providers["openrouter"].model is not None
    assert s.providers["openrouter"].model.endswith(":free")
    assert load_settings("offline").mode == "offline"
