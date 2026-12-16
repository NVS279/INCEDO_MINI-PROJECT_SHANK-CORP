"""Router accuracy on the labelled set data/eval/router_p3.yaml (deterministic, ~0 ms/query).

The threshold is the Phase 3 gate for routing; misses are printed so they can be reviewed."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import yaml

from shank_assistant.core.config import PROJECT_ROOT
from shank_assistant.query.router import INTENTS, route

ROUTER_SET = PROJECT_ROOT / "data" / "eval" / "router_p3.yaml"


def _cases(path: Path = ROUTER_SET) -> list[dict[str, object]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return list(data["cases"])


def test_router_set_covers_every_intent() -> None:
    assert {c["intent"] for c in _cases()} == set(INTENTS)


def test_router_accuracy(capsys: object) -> None:
    cases = _cases()
    misses = []
    per: Counter[str] = Counter()
    for c in cases:
        hist = tuple(c.get("history", []))  # type: ignore[arg-type]
        got = route(str(c["q"]), hist).intent
        if got == c["intent"]:
            per[str(c["intent"])] += 1
        else:
            misses.append((c["q"], c["intent"], got))
    acc = 1 - len(misses) / len(cases)
    print(f"router accuracy {acc:.3f} on {len(cases)}; misses: {misses}")
    assert acc >= 0.90, misses
