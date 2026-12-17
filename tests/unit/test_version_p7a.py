"""Phase 7A: historical-version scope, version notes and verification corrections.

Fixtures use invented policy text (not the exposed held-out documents). Positive fixtures must
pass; negative fixtures must still be dropped. NLI is faked (deterministic).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from tests.unit.test_claim_checks_p7 import _ev

from shank_assistant.generation.claim_checks import (
    identifier_numbers,
    negated,
    negation_flip,
    range_check,
)
from shank_assistant.generation.context import version_notes
from shank_assistant.generation.verification import AnswerDraft, verify
from shank_assistant.retrieval.as_of import parse_temporal, version_numbers

TODAY = date(2026, 12, 1)
CHANGE = "Version 2 reduced the remote-work limit from 4 days per week to 2 days per week."
ROW_V1 = "Employees may work remotely up to 4 days per week."
ROW_V2 = "Eligible employees may work remotely up to 2 days per week."


def _draft(*claims: tuple[str, str]) -> AnswerDraft:
    return AnswerDraft.model_validate(
        {
            "answerable": True,
            "claims": [
                {"text": t, "citations": [{"evidence_id": "E1", "quote": q}]} for t, q in claims
            ],
            "refusal_reason": "",
        }
    )


@dataclass
class _Nli:
    label: str
    entailment: float = 0.0
    contradiction: float = 0.0
    neutral: float = 0.0


class FakeNli:
    def __init__(self, label: str = "entailment", ent: float = 0.99, con: float = 0.0) -> None:
        self.s = _Nli(label, ent, con)

    def score(self, pairs: list[tuple[str, str]]) -> list[_Nli]:
        return [self.s for _ in pairs]


# --- temporal scope -----------------------------------------------------------------------------
def test_bare_year_is_a_calendar_year_range() -> None:
    sc = parse_temporal("What was the remote-work limit in 2025?", TODAY)
    assert (sc.range_start, sc.as_of, sc.explicit) == (date(2025, 1, 1), date(2025, 12, 31), True)
    assert sc.label().startswith("calendar year 2025")


def test_current_year_range_stops_at_today_and_fy_unchanged() -> None:
    assert parse_temporal("limit in 2026", TODAY).as_of == TODAY
    fy = parse_temporal("limit in FY2025-26", TODAY)
    assert (fy.range_start, fy.as_of, fy.calendar_year) == (
        date(2025, 4, 1),
        date(2026, 3, 31),
        False,
    )


def test_numbers_that_are_not_years_do_not_set_a_period() -> None:
    for q in ("Which ISO 27001 controls apply?", "Ticket 2025 is open", "FY2025-26 budget"):
        assert parse_temporal(q, TODAY).calendar_year is False


def test_named_or_archived_version_switches_on_compare_mode() -> None:
    for q in ("What was the limit under version 1?", "the archived policy", "in v2 of the policy"):
        assert parse_temporal(q, TODAY).compare
    assert version_numbers("How did it change from version 1 to version 3?") == {1, 3}
    assert not parse_temporal("What is the remote-work limit?", TODAY).compare  # current stays


# --- version notes (from authorized evidence only) ----------------------------------------------
V1 = {
    "policy_id": "POL-X",
    "policy_version": 1,
    "effective_from": "2023-04-01",
    "effective_to": "2025-06-30",
    "title": "Remote Work Policy (Version 1, archived)",
}
V2 = {
    "policy_id": "POL-X",
    "policy_version": 2,
    "effective_from": "2025-07-01",
    "effective_to": None,
    "title": "Remote Work Policy (Version 2)",
}


def test_version_note_states_period_and_version_in_force() -> None:
    sc = parse_temporal("What was the limit in 2024?", TODAY)
    notes = version_notes("q", sc, [_ev(ROW_V1, **V1), _ev(ROW_V2, **V2)], set())
    assert len(notes) == 1
    assert "calendar year 2024" in notes[0] and "In force for" in notes[0]
    assert "version 1" in notes[0].split("In force for")[1]


def test_version_note_flags_a_named_version_absent_from_evidence() -> None:
    q = "What was the limit under version 1?"
    notes = version_notes(q, parse_temporal(q, TODAY), [_ev(CHANGE, **V2)], version_numbers(q))
    assert "No evidence block is version 1" in notes[0]


def test_no_version_note_for_current_questions_or_unversioned_docs() -> None:
    q = "What is the limit?"
    assert version_notes(q, parse_temporal(q, TODAY), [_ev(ROW_V2, **V2)], set()) == []
    q2 = "What was it in 2024?"
    assert version_notes(q2, parse_temporal(q2, TODAY), [_ev(ROW_V2)], set()) == []


# --- verification corrections -------------------------------------------------------------------
def test_change_statement_is_not_a_lower_bound() -> None:
    assert range_check([("2", None)], [CHANGE]) == "none"
    assert range_check([("300000", "inr")], ["Up to INR 5,00,000 | Approver: head"]) == "within"


def test_valid_version_change_claim_survives() -> None:
    claim = (
        "In version 2 the remote-work limit was reduced from 4 days per week to 2 days per week."
    )
    rep = verify(_draft((claim, CHANGE)), {"E1": _ev(CHANGE, **V2)}, "What changed in version 2?",
                 nli=FakeNli("neutral", 0.1))  # fmt: skip
    assert len(rep.claims) == 1, rep.failures


def test_claim_restating_the_request_date_survives() -> None:
    claim = "As of 2026-12-01, employees may work remotely up to 2 days per week."
    rep = verify(_draft((claim, ROW_V2)), {"E1": _ev(ROW_V2, **V2)}, "What is the limit?",
                 nli=FakeNli("neutral", 0.1), context_dates=("2026-12-01",))  # fmt: skip
    assert len(rep.claims) == 1, rep.failures


def test_invented_date_is_still_dropped() -> None:
    claim = "As of 2019-03-05, employees may work remotely up to 2 days per week."
    rep = verify(_draft((claim, ROW_V2)), {"E1": _ev(ROW_V2, **V2)}, "What is the limit?",
                 nli=FakeNli(), context_dates=("2026-12-01",))  # fmt: skip
    assert rep.claims == [] and "number_not_in_source_line" in rep.failures


def test_identifier_numbers_are_not_quantities() -> None:
    assert identifier_numbers("version 2 of FY2025 for grade L3 and P2 in 2024") >= {
        "2",
        "3",
        "2024",
    }
    assert {"2026", "27"} <= identifier_numbers("In FY2026-27, up to 2 days per week.")
    q = "How many days per week could employees work from home in FY2026-27?"
    claim = "In FY2026-27, eligible employees could work from home up to 2 days per week."
    quote = "Eligible employees may work from home up to 2 days per week."
    rep = verify(_draft((claim, quote)), {"E1": _ev(quote)}, q, nli=FakeNli("neutral", 0.1))
    assert len(rep.claims) == 1, rep.failures


def test_bound_idiom_is_not_a_negation() -> None:
    quote = "paid at a rate not less than $500 per week"
    assert not negated(quote)
    assert not negation_flip("The minimum weekly rate is $500.", [quote])


def test_real_negation_still_flagged_and_needs_entailment() -> None:
    quote = "Contractors are not eligible for the remote-work allowance."
    claim = "Contractors are eligible for the remote-work allowance."
    assert negation_flip(claim, [quote])
    rep = verify(_draft((claim, quote)), {"E1": _ev(quote)}, "Are contractors eligible?",
                 nli=FakeNli("neutral", 0.2))  # fmt: skip
    assert rep.claims == [] and "negation_flip" in rep.failures


def test_entailment_never_overrides_a_deterministic_contradiction() -> None:
    """NLI runs only after the deterministic checks: a wrong number / range is final."""
    wrong_num = "Employees may work remotely up to 3 days per week."
    rep = verify(_draft((wrong_num, ROW_V2)), {"E1": _ev(ROW_V2, **V2)}, "What is the limit?",
                 nli=FakeNli("entailment", 0.99))  # fmt: skip
    assert rep.claims == [] and "number_not_in_source_line" in rep.failures
    row = "Purchase value: above INR 25,00,000 | Approver: CEO"
    claim = "A purchase of INR 3,00,000 is approved by the CEO."
    rep2 = verify(_draft((claim, row)), {"E1": _ev(row)}, "Who approves INR 3,00,000?",
                  nli=FakeNli("entailment", 0.99))  # fmt: skip
    assert rep2.claims == [] and "range_mismatch" in rep2.failures


# --- mixed routing (P7A) ------------------------------------------------------------------------
def test_preposition_led_document_clause_makes_a_mixed_question() -> None:
    from shank_assistant.sql.routing import route_question

    d = route_question(
        "How many laptops are due for refresh, and at what age must a laptop be replaced?"
    )
    assert d.route == "mixed", d.trace()
    single = route_question("How many laptops are due for refresh in Pune and Hyderabad?")
    assert single.route == "sql", single.trace()


def test_absence_claim_is_a_refusal_not_an_answer() -> None:
    from shank_assistant.generation.claim_checks import claim_form_problem

    q = "Which courier delivers to the Pune office?"
    bad = "The facilities guide does not specify which courier delivers to the Pune office."
    assert claim_form_problem(bad) == "claim_states_absence"
    assert claim_form_problem("Couriers deliver to reception between 09:00 and 18:00.") is None
    quote = "Couriers deliver to reception between 09:00 and 18:00."
    rep = verify(_draft((bad, quote)), {"E1": _ev(quote)}, q, nli=FakeNli())
    assert rep.claims == [] and "claim_states_absence" in rep.failures
