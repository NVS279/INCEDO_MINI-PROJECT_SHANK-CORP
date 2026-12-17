"""Phase 7 verification: negative fixtures for units, entities, claim form, negation and NLI.

Each negative fixture is a claim with a REAL quote that must still be dropped, because the
claim misstates what the quote says. NLI is faked here (deterministic); the real model is
exercised in tests/integration/test_nli_model.py when its files are installed.
"""

from __future__ import annotations

from dataclasses import dataclass

from shank_assistant.generation.answer_service import egress_approved
from shank_assistant.generation.claim_checks import (
    claim_form_problem,
    entities,
    entity_mismatch,
    negation_flip,
    number_units,
    range_check,
    unit_mismatch,
)
from shank_assistant.generation.verification import AnswerDraft, parse_draft, verify
from shank_assistant.indexing.catalog import ChunkRecord, DocumentRecord
from shank_assistant.retrieval.dense import Evidence

DOC = DocumentRecord(
    doc_id="DOC-200",
    title="Service Levels",
    owner="services",
    doc_type="policy",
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
    provenance="t",
    uploaded_by="SCE-0001",
)


def _ev(text: str, **doc: object) -> Evidence:
    d = DOC.__class__(**{**DOC.__dict__, **doc})
    return Evidence(
        ChunkRecord("DOC-200#000", d.doc_id, 0, text, "", {}, 0, len(text), 9, "h", "c"), d, 1, 1
    )


def _draft(*claims: tuple[str, str]) -> AnswerDraft:
    return AnswerDraft.model_validate(
        {
            "answerable": True,
            "claims": [
                {"text": t, "citations": [{"evidence_id": "E1", "quote": q}]} for t, q in claims
            ],
        }
    )


SLA = (
    "Severity: Sev1 | MTTR target: 6 hours | Updates: every 30 minutes\n"
    "Severity: Sev2 | MTTR target: 12 hours | Updates: every 2 hours\n"
    "Lost laptops must be reported within 2 hours. Claims are filed within 45 days.\n"
    "Contractors are not eligible for the referral bonus."
)


# ---- units -------------------------------------------------------------------------------------
def test_number_units_parsing() -> None:
    assert ("6", "hour") in number_units("MTTR target: 6 hours")
    assert ("150000", "inr") in number_units("above INR 1,50,000")
    assert ("95.6", "percent") in number_units("attainment 95.6%")
    assert ("4", "hour") in number_units("within 4 business hours")


def test_correct_number_wrong_unit_fails() -> None:
    assert unit_mismatch("Report a lost laptop within 2 days.", [SLA], "lost laptop?")
    assert unit_mismatch("Claims are filed within INR 45.", [SLA], "claims?")
    assert unit_mismatch("Report within 2 hours.", [SLA], "q") is None
    rep = verify(
        _draft(
            (
                "A lost laptop must be reported within 2 days.",
                "Lost laptops must be reported within 2 hours.",
            )
        ),
        {"E1": _ev(SLA)},
        "How quickly must a lost laptop be reported?",
    )
    assert rep.claims == [] and rep.failures == ["unit_mismatch"]


def test_unitless_source_number_is_not_a_mismatch() -> None:
    """Table cells often carry the unit in the header: '(days): 18' -> unit unknown, allowed."""
    assert unit_mismatch("Pune staff get 18 days.", ["Office: PNQ | Annual leave: 18"], "q") is None


# ---- entities ----------------------------------------------------------------------------------
def test_entities_cover_regex_and_named_families() -> None:
    e = entities("Sev3 tickets in the London office for L4 on the Gold plan in Q2")
    assert e["severity"] == {"3"} and e["office"] == {"LON"} and e["grade"] == {"4"}
    assert e["support_plan"] == {"Gold"} and e["quarter"] == {"2"}


def test_correct_value_wrong_entity_fails() -> None:
    """P3-052: a Sev1 value offered for a Sev3 question (claim does not name Sev3)."""
    q = "What is the MTTR target for Sev3 incidents?"
    assert entity_mismatch(q, "The MTTR target is 6 hours.", [SLA.splitlines()[0]])
    rep = verify(
        _draft(("The MTTR target is 6 hours.", "Severity: Sev1 | MTTR target: 6 hours")),
        {"E1": _ev(SLA)},
        q,
    )
    assert rep.claims == [] and "entity_mismatch" in rep.failures


def test_claim_naming_other_entity_fails_and_right_entity_passes() -> None:
    q = "What is the MTTR target for Sev2?"
    assert entity_mismatch(q, "Sev1 MTTR is 6 hours.", [SLA])
    assert entity_mismatch(q, "Sev2 MTTR is 12 hours.", [SLA.splitlines()[1]]) is None
    # parts without the family (a different part of a multi-part question) are not affected
    assert entity_mismatch(q, "Claims are filed within 45 days.", [SLA.splitlines()[2]]) is None


def test_explicit_contrast_claim_is_left_to_nli() -> None:
    q = "Can an L4 get a travel advance?"
    src = ["Travel advances are available to L1 and L2 employees."]
    assert entity_mismatch(q, "An L4 cannot; only L1 and L2 employees can.", src) is None
    assert entity_mismatch(q, "An L4 can get a travel advance.", src)


def test_office_aliases() -> None:
    q = "How many annual leave days do London staff get?"
    assert entity_mismatch(q, "Staff get 18 days.", ["Office: PNQ | Annual leave: 18"])
    assert entity_mismatch(q, "Staff get 25 days.", ["Office: LON | Annual leave: 25"]) is None


# ---- claim form --------------------------------------------------------------------------------
def test_question_shaped_claims_fail() -> None:
    assert claim_form_problem("What is the MTTR for Sev1?") == "claim_is_question"
    assert claim_form_problem("the MTTR for Sev1", ["The MTTR for Sev1"]) == (
        "claim_copies_subquestion"
    )
    assert claim_form_problem("The Sev1 MTTR is 6 hours.", ["the MTTR for Sev1"]) is None
    rep = verify(
        _draft(("What is the Sev1 MTTR target?", "Severity: Sev1 | MTTR target: 6 hours")),
        {"E1": _ev(SLA)},
        "Sev1 MTTR?",
    )
    assert rep.claims == [] and rep.failures == ["claim_is_question"]


# ---- negation + NLI ----------------------------------------------------------------------------
@dataclass
class _Score:
    contradiction: float
    entailment: float
    neutral: float

    @property
    def label(self) -> str:
        return max(
            ("contradiction", self.contradiction),
            ("entailment", self.entailment),
            ("neutral", self.neutral),
            key=lambda x: x[1],
        )[0]


class _FakeNli:
    def __init__(self, *scores: _Score) -> None:
        self.scores, self.calls = list(scores), 0

    def score(self, pairs: list[tuple[str, str]]) -> list[_Score]:
        self.calls += 1
        return self.scores[: len(pairs)]


NEG_Q = "Are contractors eligible for the referral bonus?"
NEG_QUOTE = "Contractors are not eligible for the referral bonus."


def test_negated_quote_cannot_pass_as_affirmative_claim() -> None:
    assert negation_flip("Contractors are eligible for the bonus.", [NEG_QUOTE])
    assert not negation_flip("Contractors are not eligible.", [NEG_QUOTE])
    # a negation elsewhere in the quote is irrelevant (dev false drop G5-R007)
    row = "Stage: Level 3 | Who: Head of Service Delivery | When: Sev1 not restored after 4 hours"
    assert not negation_flip("The Head of Service Delivery is listed at Level 3.", [row])
    draft = _draft(("Contractors are eligible for the referral bonus.", NEG_QUOTE))
    no_nli = verify(draft, {"E1": _ev(SLA)}, NEG_Q)  # NLI unavailable: fail closed
    assert no_nli.claims == [] and no_nli.failures == ["negation_flip"]
    neutral = verify(draft, {"E1": _ev(SLA)}, NEG_Q, nli=_FakeNli(_Score(0.3, 0.2, 0.5)))
    assert neutral.claims == [] and "negation_flip" in neutral.failures


def test_nli_contradiction_drops_claim_and_never_rescues() -> None:
    draft = _draft(("Sev1 MTTR is 6 hours.", "Severity: Sev1 | MTTR target: 6 hours"))
    contra = verify(draft, {"E1": _ev(SLA)}, "Sev1 MTTR?", nli=_FakeNli(_Score(0.95, 0.0, 0.05)))
    assert contra.claims == [] and contra.failures == ["nli_contradiction"]
    ok = verify(draft, {"E1": _ev(SLA)}, "Sev1 MTTR?", nli=_FakeNli(_Score(0.0, 0.99, 0.01)))
    assert len(ok.claims) == 1 and ok.claims[0].nli == "entailment" and ok.nli_used
    # a deterministic failure is never rescued by an entailment score
    bad_unit = _draft(("Sev1 MTTR is 6 days.", "Severity: Sev1 | MTTR target: 6 hours"))
    fake = _FakeNli(_Score(0.0, 1.0, 0.0))
    rep = verify(bad_unit, {"E1": _ev(SLA)}, "Sev1 MTTR?", nli=fake)
    assert rep.claims == [] and rep.failures == ["unit_mismatch"] and fake.calls == 0


def test_unrelated_true_quote_does_not_validate_wrong_answer() -> None:
    """The quote is real, but it is about Sev2 while the claim states a Sev1 figure."""
    draft = _draft(("Sev1 MTTR is 12 hours.", "Severity: Sev2 | MTTR target: 12 hours"))
    rep = verify(draft, {"E1": _ev(SLA)}, "What is the Sev1 MTTR?")
    assert rep.claims == [] and rep.failures == ["entity_mismatch"]


def test_question_value_rule_application_is_not_dropped_by_nli() -> None:
    """NLI cannot do range inclusion: 3,00,000 within 'Up to 5,00,000' looked contradictory."""
    ev = _ev("Purchase value (INR): Up to 5,00,000 | Approver: department head")
    row = "Purchase value (INR): Up to 5,00,000 | Approver: department head"
    draft = _draft(("A purchase of INR 3,00,000 is approved by the department head.", row))
    rep = verify(
        draft,
        {"E1": ev},
        "Who approves a purchase of INR 3,00,000?",
        nli=_FakeNli(_Score(0.99, 0.0, 0.01)),
    )
    assert len(rep.claims) == 1


def test_question_value_outside_the_cited_bound_is_dropped() -> None:
    """Local P7 dev output: 'INR 3,00,000 ... approved by the CEO' citing 'Above 25,00,000'."""
    ev = _ev("Purchase value (INR): Above 25,00,000 | Approver: CEO")
    draft = _draft(
        (
            "A purchase of INR 3,00,000 is approved by the CEO.",
            "Purchase value (INR): Above 25,00,000 | Approver: CEO",
        )
    )
    rep = verify(draft, {"E1": ev}, "Who approves a purchase of INR 3,00,000?")
    assert rep.claims == [] and rep.failures == ["range_mismatch"]
    assert range_check([("300000", "inr")], ["Up to 5,00,000"]) == "within"
    assert range_check([("300000", "inr")], ["Approver: CEO"]) == "none"


def test_nli_failure_leaves_deterministic_result_and_is_reported() -> None:
    class Broken:
        def score(self, pairs: list[tuple[str, str]]) -> list[_Score]:
            raise MemoryError("low RAM")

    draft = _draft(("Sev1 MTTR is 6 hours.", "Severity: Sev1 | MTTR target: 6 hours"))
    rep = verify(draft, {"E1": _ev(SLA)}, "Sev1 MTTR?", nli=Broken())
    assert len(rep.claims) == 1 and not rep.nli_used


# ---- parser + egress approval ------------------------------------------------------------------
def test_parse_draft_accepts_null_refusal_reason_and_fences() -> None:
    raw = '```json\n{"answerable": true, "claims": [], "refusal_reason": null}\n```'
    d = parse_draft(raw)
    assert d is not None and d.refusal_reason == ""
    assert parse_draft('{"answerable": "maybe", "claims": []}') is None
    stray = '{"answerable": true, "claims": [{"text": "a", "citations": []}, ""]}'
    d2 = parse_draft(stray)
    assert d2 is not None and len(d2.claims) == 1
    assert parse_draft("not json") is None


def test_egress_approval_public_or_synthetic_only() -> None:
    synthetic_internal = _ev("x")
    public_external = _ev("x", classification="public", synthetic=False)
    real_internal = _ev("x", synthetic=False)
    unknown = _ev("x", classification="weird", synthetic=False)
    assert egress_approved([synthetic_internal, public_external])
    assert not egress_approved([synthetic_internal, real_internal])
    assert not egress_approved([unknown])
