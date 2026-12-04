"""Fact helpers and the markup-lite model used by the corpus generator."""

from __future__ import annotations

import pytest

from shank_assistant.corpus.build import resolve_acl, validate_rows
from shank_assistant.corpus.facts import fact, inr, load_facts, version
from shank_assistant.corpus.markup import Bullets, Heading, Para, Table, parse_markup


def test_inr_grouping() -> None:
    assert inr(150000) == "1,50,000"
    assert inr(2500) == "2,500"
    assert inr(2500000) == "25,00,000"
    assert inr(1234567.5, 2) == "12,34,567.50"
    assert inr(999) == "999"


def test_versioned_fact_lookup() -> None:
    f = load_facts()
    assert version(f, "travel.per_diem_domestic_inr", 3)["values"]["L3"] == 4000
    assert fact(f, "company.founded_year") == 2009
    with pytest.raises(KeyError):
        version(f, "travel.per_diem_domestic_inr", 9)


def test_markup_parse() -> None:
    els = parse_markup(
        "# T\n\nPara one\ncontinues.\n\n- a\n- b\n\n| h1 | h2 |\n|---|---|\n| x | y |\n"
    )
    assert els == [
        Heading(1, "T"),
        Para("Para one continues."),
        Bullets(("a", "b")),
        Table(("h1", "h2"), (("x", "y"),)),
    ]


def test_restricted_doc_with_org_wide_acl_is_rejected() -> None:
    row = {
        "doc_id": "D",
        "access_scope": "named_sensitive",
        "classification": "restricted",
        "read_principals": "all_employees",
        "source_type": "rich",
        "authority": "x",
        "policy_id": "",
        "effective_from": "",
    }
    errs = validate_rows([row])
    assert any("organisation-wide" in e for e in errs)
    assert any("named grants" in e for e in errs)


def test_unknown_acl_macro_rejected() -> None:
    with pytest.raises(ValueError):
        resolve_acl(["everyone"], None)  # type: ignore[arg-type]
