"""Phase 5 parser fixes found on DEV cases (G5-D016/017/028-030): plural values, order-free
multi-word values, and clause-scoped parsing of mixed SQL + document questions."""

from __future__ import annotations

import pytest

from shank_assistant.sql.nl2sql import _value_in, data_clause


@pytest.mark.parametrize(
    ("q", "value", "hit"),
    [
        ("how many laptops are there", "Laptop", True),
        ("how many monitors in pune", "Monitor", True),
        ("how many assets are due for refresh", "Refresh due", True),
        ("how many assets are in service", "In service", True),
        ("what service desk queue", "In service", False),  # single content word needs the phrase
        ("laptop bags", "Monitor", False),
    ],
)
def test_value_in(q: str, value: str, hit: bool) -> None:
    assert _value_in(q, value) is hit


@pytest.mark.parametrize(
    ("q", "clause"),
    [
        (
            "How many client-months had service credits due, and what is the Gold plan's target?",
            "How many client-months had service credits due",
        ),
        (
            "How many employees are in the London office, and how many leave days do staff get?",
            "How many employees are in the London office",
        ),
        ("How many P2 tickets breached the SLA?", "How many P2 tickets breached the SLA?"),
        # No clause names a dataset: the whole question is kept.
        ("What is the policy, and who approves it?", "What is the policy, and who approves it?"),
    ],
)
def test_data_clause(q: str, clause: str) -> None:
    assert data_clause(q) == clause
