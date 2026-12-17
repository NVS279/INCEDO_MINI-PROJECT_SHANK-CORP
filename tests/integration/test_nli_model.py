"""Real NLI model (P7): entailment / contradiction on project-style claims. Skipped when the
pinned model files are not installed (`tasks.py fetch-models --nli`)."""

from __future__ import annotations

import pytest

from shank_assistant.core.config import load_settings
from shank_assistant.generation.nli import NliModel


@pytest.fixture(scope="module")
def nli() -> NliModel:
    s = load_settings(profile="offline")
    v = s.verification
    m = NliModel(v.model_dir(s.data_path / s.reranking.cache_dir), v.nli_file, v.nli_max_tokens)
    if not m.available():
        pytest.skip("NLI model files not installed")
    return m


def test_table_row_entails_correct_and_contradicts_wrong_value(nli: NliModel) -> None:
    row = "Grade: L3 | Domestic per diem (INR): 4,000"
    ok, bad = nli.score(
        [
            (row, "The L3 domestic per diem is INR 4,000."),
            (row, "The L3 domestic per diem is INR 5,500."),
        ]
    )
    assert ok.label == "entailment"
    assert bad.contradiction >= 0.8


def test_negation_and_entity_swap_contradict(nli: NliModel) -> None:
    neg, ent = nli.score(
        [
            (
                "Contractors are not eligible for the referral bonus.",
                "Contractors are eligible for the referral bonus.",
            ),
            ("Sev1: MTTR target 6 hours", "The MTTR target for Sev3 incidents is 6 hours."),
        ]
    )
    assert neg.contradiction >= 0.8
    assert ent.contradiction >= 0.8
