"""Verify hosted providers with the MINIMUM number of live calls (Phase 6, zero-cost).

  python scripts/verify_providers.py list                 # model listings (no prompt content)
  python scripts/verify_providers.py smoke PROVIDER MODEL  # ONE synthetic public generation

Every call is an approved synthetic smoke probe through GuardedTransport + EgressPolicy (the
production config is not changed). Keys are read by the settings loader from the environment/.env
and are never printed or written; the report records only key PRESENCE, model ids, pricing
fields and call counts. Output: docs/experiments/p6_providers/verification.json
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from typing import Any

from shank_assistant.core.classification import Classification
from shank_assistant.core.config import PROJECT_ROOT, ProviderSecrets, load_settings
from shank_assistant.generation.hosted_clients import GeminiClient, GroqClient, OpenRouterClient
from shank_assistant.generation.llm_client import ChatMessage, GenerationRequest, Role
from shank_assistant.guardrails.egress import EgressPolicy, EgressRequest

OUT = PROJECT_ROOT / "docs" / "experiments" / "p6_providers" / "verification.json"
CLIENTS = {"groq": GroqClient, "openrouter": OpenRouterClient, "gemini": GeminiClient}
PROBE_PROMPT = "Reply with exactly the word OK."


def _policy() -> EgressPolicy:
    s = load_settings(
        overrides={"mode": "hosted", "security_gate": {"smoke_probes_approved": True}}
    )
    return EgressPolicy(s)


def _ticket(provider: str) -> EgressRequest:
    return EgressRequest(provider, "smoke_probe", (Classification.PUBLIC,), False, True)


def _load() -> dict[str, Any]:
    return json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"calls": []}


def _save(report: dict[str, Any]) -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2), encoding="utf-8")


def _key(secrets: ProviderSecrets, provider: str) -> Any:
    return getattr(secrets, f"{provider}_api_key")


def list_models(report: dict[str, Any]) -> None:
    secrets, policy = ProviderSecrets(), _policy()
    now = datetime.now(UTC).isoformat(timespec="seconds")
    report["key_present"] = {p: _key(secrets, p) is not None for p in CLIENTS}
    for prov, cls in CLIENTS.items():
        key = _key(secrets, prov)
        if key is None:
            report.setdefault("providers", {})[prov] = {"status": "disabled: no key"}
            continue
        c = cls("list:free", key, policy, ("list:free",))
        entry: dict[str, Any] = {}
        path = "/models?pageSize=1000" if prov == "gemini" else "/models"
        r = c.send("GET", path, _ticket(prov))
        report["calls"].append({"at": now, "provider": prov, "kind": "list", "http": r.status_code})
        entry["list_http"] = r.status_code
        if r.status_code == 200:
            data = r.json()
            if prov == "gemini":
                entry["models"] = sorted(
                    m["name"].removeprefix("models/")
                    for m in data.get("models", [])
                    if "generateContent" in m.get("supportedGenerationMethods", [])
                )
            elif prov == "groq":
                entry["models"] = sorted(m["id"] for m in data.get("data", []))
            else:
                free = [
                    m
                    for m in data.get("data", [])
                    if m["id"].endswith(":free")
                    and str(m.get("pricing", {}).get("prompt")) in ("0", "0.0")
                    and str(m.get("pricing", {}).get("completion")) in ("0", "0.0")
                ]
                entry["free_models"] = sorted(m["id"] for m in free)
                entry["free_context"] = {m["id"]: m.get("context_length") for m in free}
        if prov == "openrouter":
            k = c.send("GET", "/key", _ticket(prov))
            report["calls"].append(
                {"at": now, "provider": prov, "kind": "key_info", "http": k.status_code}
            )
            if k.status_code == 200:
                d = k.json().get("data", {})
                entry["account"] = {
                    f: d.get(f) for f in ("is_free_tier", "limit", "usage", "limit_remaining")
                }
        report.setdefault("providers", {})[prov] = entry


def smoke(report: dict[str, Any], prov: str, model: str) -> None:
    secrets, policy = ProviderSecrets(), _policy()
    key = _key(secrets, prov)
    if key is None:
        raise SystemExit(f"{prov}: no key; provider stays disabled")
    c = CLIENTS[prov](model, key, policy, (model,), timeout_s=40.0)
    req = GenerationRequest(
        messages=(
            ChatMessage(role=Role.USER, content=PROBE_PROMPT, classification=Classification.PUBLIC),
        ),
        purpose="smoke_probe",
        max_tokens=8,
        payload_scan_passed=True,
    )
    now = datetime.now(UTC).isoformat(timespec="seconds")
    try:
        out = c.generate(req)
        result = {
            "ok": True,
            "text": out.text.strip()[:20],
            "latency_ms": round(out.latency_ms),
            "usage": out.usage.model_dump(),
            "ratelimit": c.last_stats.get("ratelimit", {}),
        }
    except Exception as exc:  # recorded, never faked
        result = {"ok": False, "error": str(exc)[:120]}
    report["calls"].append({"at": now, "provider": prov, "kind": "smoke", "model": model, **result})
    print(prov, model, result)


def main(argv: list[str]) -> int:
    report = _load()
    if argv[:1] == ["list"]:
        list_models(report)
    elif argv[:1] == ["smoke"] and len(argv) == 3:
        smoke(report, argv[1], argv[2])
    else:
        print(__doc__)
        return 2
    report["total_live_calls"] = len(report["calls"])
    _save(report)
    print(json.dumps({k: v for k, v in report.items() if k != "calls"}, indent=1)[:4000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
