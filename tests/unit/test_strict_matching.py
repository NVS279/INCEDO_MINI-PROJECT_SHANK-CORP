"""Errata v1.2 answer matching: a wrong answer that merely CONTAINS the expected number or
phrase must not pass (Phase 5 hardening, docs/adr/0020)."""

from __future__ import annotations

import pytest

from shank_assistant.evaluation.metrics import contains_all, strict_contains_all, strict_match


@pytest.mark.parametrize(
    ("answer", "expected", "unit"),
    [
        ("You can work from home 30 days a year.", "3", None),  # 3 inside 30
        ("There were 13 cases.", "3", None),
        ("Policy updated in 2023.", "3", None),
        ("The per diem is INR 3,500.", "3", None),
        ("Backups are kept 35 weeks.", "35", "days"),  # right number, wrong unit
        ("The receipt limit is 500 items.", "500", "INR"),
        ("Approved by the three-member board.", "HR", None),  # 'HR' inside 'three'
        ("Requests are P41 by default.", "P4", None),
        ("Commission is 6 per cent of revenue.", "6%", None),  # percent label needs %
    ],
)
def test_wrong_answers_with_the_expected_token_fail(
    answer: str, expected: str, unit: str | None
) -> None:
    assert not strict_match(answer, expected, unit)


@pytest.mark.parametrize(
    ("answer", "expected", "unit"),
    [
        ("Daily backups are retained for 35 days.", "35", "days"),
        ("The limit is INR 1,50,000.", "1,50,000", "INR"),
        ("The limit is ₹150000.", "1,50,000", "INR"),
        ("Up to 5 authorised contacts.", "five", None),
        ("There are two interviews.", "Two", None),
        ("Attainment was 95.6%.", "95.6", "%"),
        ("New logo contracts earn 6% of first-year value.", "6%", None),
        ("Paid at 1.5 times the base rate.", "1.5", "times"),
        ("Requests are P4 by default.", "P4", None),
    ],
)
def test_correct_answers_pass(answer: str, expected: str, unit: str | None) -> None:
    assert strict_match(answer, expected, unit)


def test_legacy_substring_rule_would_accept_what_strict_rejects() -> None:
    wrong = "Employees may work from home 30 days a year."
    assert contains_all(wrong, ["3"]) and not strict_contains_all(wrong, ["3"], {"3": "days"})


def test_unit_must_be_near_the_number() -> None:
    """Proximity rule: the unit follows the number (before the next number, <= 30 chars) or
    shortly precedes it. Phase 7 fixed the limitation that a NEIGHBOURING number's unit counted."""
    ok = "Reduced from 180 days to 90 days."
    assert strict_contains_all(ok, ["180", "90"], {"180": "days", "90": "days"})
    far = "The answer is 90. " + "Other unrelated policy text goes here for a while. " + "days"
    assert not strict_match(far, "90", "days")


def test_neighbouring_numbers_unit_does_not_count() -> None:
    """P7 negative fixture: right number, but the unit belongs to the next number."""
    assert not strict_match("Report within 2 and escalate after 3 days.", "2", "days")
    assert not strict_match("Fee 45 or INR 500 per claim.", "45", "inr")
    assert strict_match("Report within 2 days and escalate after 3 hours.", "2", "days")
    assert strict_match("The limit is INR 500 per claim.", "500", "inr")
    assert strict_match("Annual leave (days): 18", "18", "days")
