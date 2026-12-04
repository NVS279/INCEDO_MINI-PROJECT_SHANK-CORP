"""Fact lookup helpers used by document templates (values are never typed into templates).

Templates call `fact("travel.hotel_cap_domestic_metro_inr.L3")` or
`version("travel.per_diem_domestic_inr", 3)` so every number in a generated document comes from
`data/facts.yaml`. Changing a fact and regenerating updates every document consistently.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import yaml

DATA_DIR = Path(__file__).resolve().parents[3] / "data"


def load_facts(path: Path = DATA_DIR / "facts.yaml") -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("facts.yaml root must be a mapping")
    return data


def fact(facts: dict[str, Any], dotted: str) -> Any:
    node: Any = facts
    for part in dotted.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        else:
            raise KeyError(f"unknown fact key: {dotted}")
    return node


def version(facts: dict[str, Any], dotted: str, ver: int) -> dict[str, Any]:
    """Return the entry of a VERSIONED fact list with the given policy version."""
    entries = fact(facts, dotted)
    if not isinstance(entries, list):
        raise KeyError(f"fact is not versioned: {dotted}")
    for e in entries:
        if isinstance(e, dict) and e.get("version") == ver:
            return e
    raise KeyError(f"{dotted} has no version {ver}")


def inr(value: float | int | Decimal, decimals: int = 0) -> str:
    """Indian digit grouping: 150000 -> '1,50,000'; 1234567.5 (2dp) -> '12,34,567.50'."""
    q = Decimal(str(value)).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    sign = "-" if q < 0 else ""
    whole, _, frac = f"{abs(q):.{decimals}f}".partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join([*groups, tail])
    return sign + whole + (f".{frac}" if decimals else "")


def round2(value: Decimal | float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
