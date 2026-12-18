"""Deterministic claim verification and evaluation metric helpers."""

from __future__ import annotations

from shank_assistant.evaluation.metrics import contains_all, contains_any, ranking_metrics
from shank_assistant.generation.verification import (
    AnswerDraft,
    clean_claim_text,
    numbers_in,
    parse_draft,
    verify,
)
from shank_assistant.indexing.catalog import ChunkRecord, DocumentRecord
from shank_assistant.retrieval.dense import Evidence

TEXT = "Grade: L3 | Domestic per diem (INR per day): INR 4,000\n\nGrade: L4 | INR 5,500"
DOC = DocumentRecord(
    doc_id="DOC-085",
    title="Travel",
    owner="finance",
    doc_type="travel_expense_policy",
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
    uploaded_by="SCE-0276",
)
EV = Evidence(
    ChunkRecord("DOC-085#001", "DOC-085", 1, TEXT, "", {"pages": [1]}, 100, 175, 20, "h", "c"),
    DOC,
    0.8,
    1,
)


def _draft(text: str, eid: str, quote: str) -> AnswerDraft:
    return AnswerDraft.model_validate(
        {
            "answerable": True,
            "claims": [{"text": text, "citations": [{"evidence_id": eid, "quote": quote}]}],
        }
    )


def test_verified_quote_maps_to_document_offset() -> None:
    rep = verify(
        _draft(
            "L3 per diem is INR 4,000.",
            "E1",
            "Grade: L3 | Domestic per diem (INR per day): INR 4,000",
        ),
        {"E1": EV},
        "What is the L3 per diem?",
    )
    assert len(rep.claims) == 1 and rep.citations_verified == 1
    cit = rep.claims[0].citations[0]
    assert cit.start_in_doc == 100


def test_fabricated_quote_is_dropped() -> None:
    rep = verify(_draft("L3 per diem is INR 9,000.", "E1", "INR 9,000 per day"), {"E1": EV}, "q")
    assert rep.claims == [] and "quote_not_found" in rep.failures


def test_unknown_evidence_id_is_dropped() -> None:
    rep = verify(_draft("x is INR 4,000", "E7", "INR 4,000"), {"E1": EV}, "q")
    assert rep.claims == [] and "unknown_evidence_id" in rep.failures


def test_number_not_in_source_line_is_dropped_but_question_numbers_allowed() -> None:
    bad = verify(_draft("L3 gets INR 4,500.", "E1", "INR 4,000"), {"E1": EV}, "q")
    assert bad.claims == [] and "number_not_in_source_line" in bad.failures
    ok = verify(
        _draft("As of 2026-12-01, L3 gets INR 4,000.", "E1", "INR 4,000"),
        {"E1": EV},
        "As of 2026-12-01 what does L3 get?",
    )
    assert len(ok.claims) == 1


def test_output_guard_and_parsing() -> None:
    assert (
        clean_claim_text("See [policy](http://evil.example) at https://x.example now")
        == "See policy at now"
    )
    assert numbers_in("INR 1,50,000 and 84.00 and L3 and INR3,500") == {"150000", "84", "3", "3500"}
    assert parse_draft("not json") is None
    assert parse_draft('{"answerable": false, "claims": [], "refusal_reason": "none"}') is not None


def test_metrics_helpers() -> None:
    assert contains_all("The cap is INR 1,50,000.", ["150000"])
    assert contains_any("Project Kestrel", ["kestrel"])
    m = ranking_metrics(["a", "b", "c"], {"b", "z"}, 3)
    assert m == {"hit@3": 1.0, "recall@3": 0.5, "rr": 0.5}


def test_number_from_another_table_row_is_dropped() -> None:
    """Quote from the L3 row cannot support the L4 value that sits in the same chunk."""
    rep = verify(_draft("L3 gets INR 5,500.", "E1", "Grade: L3"), {"E1": EV}, "q")
    assert rep.claims == [] and "number_not_in_source_line" in rep.failures


def test_quote_matching_ignores_whitespace_and_ellipsis_only() -> None:
    ocr = "GradeDomestic per diem\n\nL3 INR3,500\n\nL4 INR 5,000"
    ev = Evidence(
        ChunkRecord("DOC-088#004", "DOC-088", 4, ocr, "", {}, 10, 10 + len(ocr), 9, "h", "c"),
        DOC,
        0.7,
        1,
    )
    joined = verify(_draft("L3 was INR 3,500.", "E1", "...L3INR3,500..."), {"E1": ev}, "q")
    assert len(joined.claims) == 1
    cit = joined.claims[0].citations[0]
    assert cit.quote == "L3 INR3,500"  # citation shows the real source text
    assert (cit.start_in_doc, cit.end_in_doc) == (10 + ocr.index("L3"), 10 + ocr.index("L3") + 11)
    parts = verify(_draft("L3 INR 3,500", "E1", "GradeDomestic ... L3 INR3,500"), {"E1": ev}, "q")
    assert len(parts.claims) == 1 and parts.claims[0].citations[0].quote.startswith("Grade")
    # Phase 7C (ADR 0026): letter case is folded, every other character must still match.
    recased = verify(_draft("L3 INR 3,500", "E1", "l3 inr3,500"), {"E1": ev}, "q")
    assert len(recased.claims) == 1 and recased.claims[0].citations[0].quote == "L3 INR3,500"
    changed = verify(_draft("L3 INR 3,500", "E1", "L3 INR3,600"), {"E1": ev}, "q")
    assert changed.claims == []


ROWS = (
    "Office: BLR | Governing policy: POL-HR-LEAVE v3 | Annual leave (days): 18 | Sick: 10\n\n"
    "Office: PNQ | Governing policy: POL-HR-LEAVE v3 | Annual leave (days): 20 | Sick: 12"
)


def _ev(text: str, title: str = "Travel") -> Evidence:
    doc = DOC.__class__(**{**DOC.__dict__, "title": title})
    return Evidence(
        ChunkRecord("DOC-143#000", "DOC-143", 0, text, "", {}, 0, len(text), 9, "h", "c"), doc, 1, 1
    )


def test_table_row_quote_may_skip_cells_within_one_row_only() -> None:
    """exp_015 P3-012: the model dropped the 'Governing policy' cell of the PNQ row."""
    ev = _ev(ROWS)
    ok = verify(
        _draft("PNQ staff get 20 days.", "E1", "Office: PNQ | Annual leave (days): 20"),
        {"E1": ev},
        "q",
    )
    assert len(ok.claims) == 1
    assert ok.claims[0].citations[0].quote.startswith("Office: PNQ")
    # cells from two different rows can never be stitched into one quote
    stitched = verify(
        _draft("BLR staff get 20 days.", "E1", "Office: BLR | Annual leave (days): 20"),
        {"E1": ev},
        "q",
    )
    assert stitched.claims == [] and "quote_not_found" in stitched.failures
    # out-of-order cells and invented cells still fail
    for bad in ("Annual leave (days): 20 | Office: PNQ", "Office: PNQ | Annual leave (days): 25"):
        assert verify(_draft("x", "E1", bad), {"E1": ev}, "q").claims == []


def test_ocr_noise_glyph_is_ignored_but_digits_are_not() -> None:
    """exp_015 P1-009: Tesseract wrote 'L1° INR 2,000'; the model quoted 'L1 INR 2,000'."""
    ev = _ev("Grade: Domestic per diem | :\n\nL1° INR 2,000 | ;\n\nL2 INR 2,500")
    ok = verify(_draft("L1 got INR 2,000.", "E1", "L1 INR 2,000"), {"E1": ev}, "q")
    assert len(ok.claims) == 1 and ok.claims[0].citations[0].quote == "L1° INR 2,000"
    assert verify(_draft("L1 got INR 2,500.", "E1", "L1 INR 2,500"), {"E1": ev}, "q").claims == []


def test_cited_title_is_not_a_claimed_number_but_other_numbers_are() -> None:
    """exp_015 P3-025: '(Version 2)' copied from the cited title is not a value claim."""
    ev = _ev("Claims must be submitted within 30 days.", "Expense Policy (Version 2)")
    ok = verify(
        _draft(
            "Per the Expense Policy (Version 2), the window is 30 days.", "E1", "within 30 days"
        ),
        {"E1": ev},
        "q",
    )
    assert len(ok.claims) == 1
    bad = verify(
        _draft("Per the Expense Policy (Version 2), the window is 2 days.", "E1", "within 30 days"),
        {"E1": ev},
        "q",
    )
    assert bad.claims == [] and "number_not_in_source_line" in bad.failures


def test_relevance_ignores_question_words_repeated_in_claim_text() -> None:
    """exp_015 P3-047: 'The payment terms for the Bluefin MSA are ...' over a payroll quote."""
    from shank_assistant.generation.answer_service import answer_relevance
    from shank_assistant.generation.verification import (
        VerificationReport,
        VerifiedClaim,
        cited_line,
    )

    text = "Approved claims are paid with the next monthly payroll run."
    ev = _ev(text, "Expense Reimbursement Policy")
    rep = verify(
        _draft("The payment terms for the Bluefin MSA are the next payroll run.", "E1", text),
        {"E1": ev},
        "q",
    )
    assert isinstance(rep, VerificationReport) and isinstance(rep.claims[0], VerifiedClaim)
    assert cited_line(rep.claims[0].citations[0]) == text
    q = "What are the payment terms in the Bluefin MSA?"
    assert answer_relevance(q, rep) < 0.5
    on_topic = verify(_draft("Claims are paid monthly.", "E1", text), {"E1": ev}, "q")
    assert answer_relevance("When are approved expense claims paid?", on_topic) >= 0.5
