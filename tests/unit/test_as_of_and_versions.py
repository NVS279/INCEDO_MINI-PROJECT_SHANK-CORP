"""As-of parsing and deterministic version selection, incl. the Phase 0 S09 regression."""

from __future__ import annotations

from datetime import date

import pytest

from shank_assistant.indexing.catalog import ChunkRecord, DocumentRecord
from shank_assistant.retrieval.as_of import parse_temporal
from shank_assistant.retrieval.dense import Evidence, select_versions, version_filter

TODAY = date(2026, 12, 1)


def test_fiscal_year_is_a_range() -> None:
    """Phase 2 fix: a fiscal year is [1 Apr, 31 Mar], so a mid-year policy change keeps BOTH
    versions (Phase 1 used 1 Apr only and missed the later version)."""
    scope = parse_temporal("How many WFH days in FY2026-27?", TODAY)
    assert (scope.range_start, scope.as_of) == (date(2026, 4, 1), date(2027, 3, 31))
    assert "2026-04-01" in scope.label() and "2027-03-31" in scope.label()
    assert parse_temporal("in FY2026-28", TODAY).range_start is None  # malformed: not guessed


@pytest.mark.parametrize(
    ("question", "expected", "explicit"),
    [
        ("As of 2026-12-01, what is the bonus?", date(2026, 12, 1), True),
        ("What was it on 1 June 2025?", date(2025, 6, 1), True),
        ("What was it on June 3, 2025?", date(2025, 6, 3), True),
        ("per diem in March 2025", date(2025, 3, 1), True),
        ("per diem in FY2025-26", date(2026, 3, 31), True),  # range end; start below
        ("What is the per diem?", TODAY, False),
        ("What happened on 2026-02-31?", TODAY, False),  # impossible date ignored, not guessed
    ],
)
def test_parse_temporal_dates(question: str, expected: date, explicit: bool) -> None:
    scope = parse_temporal(question, TODAY)
    assert scope.as_of == expected
    assert scope.explicit is explicit


@pytest.mark.parametrize(
    ("question", "compare"),
    [
        ("How did the per diem change?", True),
        ("Compare version 2 and version 3", True),
        ("What was the previous limit?", True),
        ("What is the per diem for L3?", False),
    ],
)
def test_compare_intent(question: str, compare: bool) -> None:
    assert parse_temporal(question, TODAY).compare is compare


def _ev(
    doc_id: str,
    policy: str | None,
    ver: int | None,
    eff_from: str | None,
    eff_to: str | None = None,
) -> Evidence:
    doc = DocumentRecord(
        doc_id=doc_id,
        title=doc_id,
        owner="hr",
        doc_type="hr_policy",
        source_type="rich",
        format="pdf",
        classification="internal",
        access_scope="employee_wide",
        read_principals=("all_employees",),
        authority="internal_policy",
        lifecycle="published",
        file_relpath="x",
        sha256="0",
        size_bytes=1,
        synthetic=True,
        provenance="test",
        uploaded_by="SCE-0001",
        policy_id=policy,
        policy_version=ver,
        effective_from=eff_from,
        effective_to=eff_to,
    )
    chunk = ChunkRecord(f"{doc_id}#000", doc_id, 0, "text", "", {}, 0, 4, 1, "h", "c")
    return Evidence(chunk, doc, 0.9, 1)


# Phase 0 S09: referral bonus v2 current (2025-07-01) + v3 approved_future (2027-04-01).
REFERRAL = [
    _ev("REF-V3", "POL-HR-REFERRAL", 3, "2027-04-01"),
    _ev("REF-V2", "POL-HR-REFERRAL", 2, "2025-07-01"),
    _ev("OTHER", None, None, None),
]


def test_s09_regression_future_version_never_selected_before_effective_date() -> None:
    kept, dropped = select_versions(REFERRAL, date(2026, 12, 1), compare=False)
    assert [e.doc.doc_id for e in kept] == ["REF-V2", "OTHER"]
    assert dropped == 1


def test_future_version_applies_once_effective() -> None:
    kept, _ = select_versions(REFERRAL, date(2027, 5, 1), compare=False)
    assert [e.doc.doc_id for e in kept] == ["REF-V3", "OTHER"]


def test_compare_mode_keeps_all_versions() -> None:
    kept, dropped = select_versions(REFERRAL, date(2026, 12, 1), compare=True)
    assert dropped == 0 and len(kept) == 3


def test_version_filter_window() -> None:
    assert version_filter(date(2026, 12, 1), compare=False) == [
        {"key": "eff_from", "range": {"lte": 20261201}},
        {"key": "eff_to", "range": {"gte": 20261201}},
    ]
    assert version_filter(date(2026, 12, 1), compare=True) == [
        {"key": "eff_from", "range": {"lte": 20261201}}
    ]


@pytest.mark.parametrize(
    ("question", "compare"),
    [
        # "history" naming a record is NOT a comparison request (P5 hardening, superseded
        # version leaked into a current-state answer). Dev wording, not the held-out question.
        ("How long is conversation history retained?", False),
        ("Where can I see my ticket history?", False),
        ("Is chat history stored for the assistant?", False),
        # Version sense still compares.
        ("What is the version history of the leave policy?", True),
        ("Show the history of the travel policy", True),
        ("How has the expense policy changed?", True),
    ],
)
def test_history_noun_does_not_switch_on_compare(question: str, compare: bool) -> None:
    from datetime import date

    from shank_assistant.retrieval.as_of import parse_temporal

    assert parse_temporal(question, date(2026, 12, 1)).compare is compare
