"""Phase 5 corpus: 180 plan items, lifecycle/version links, distinctness, and agreement between
generated documents and the canonical business database used by the SQL route."""

from __future__ import annotations

import csv
import sqlite3
import warnings
from pathlib import Path
from typing import Any

import pytest

from shank_assistant.core.config import load_settings
from shank_assistant.corpus.build import build_corpus
from shank_assistant.corpus.distinct import near_duplicates
from shank_assistant.ingestion.parsers import parse_file

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def p5(tmp_path_factory: pytest.TempPathFactory, generated_dir: Path) -> tuple[Path, Any]:
    root = tmp_path_factory.mktemp("corpus_p5")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        res = build_corpus(
            "P5",
            out_root=root / "data" / "raw",
            metadata_path=root / "metadata.csv",
            generated_dir=generated_dir,
            rel_root=root,
        )
    assert res.errors == []
    return root, {r["doc_id"]: r for r in res.rows}


def test_180_plan_items_with_two_planned_quarantines(p5: tuple[Path, Any]) -> None:
    _, rows = p5
    assert len(rows) == 180
    assert sorted(d for d, r in rows.items() if r["classification"] == "unknown") == [
        "DOC-097",
        "DOC-117",
    ]
    assert {r["owner"] for r in rows.values()} >= {"it", "operations", "finance", "sales", "hr"}
    # every restricted item is readable through named grants only (validated by the builder,
    # asserted again here because the expansion added eight restricted documents)
    for r in rows.values():
        if r["classification"] == "restricted":
            assert all(
                a.startswith(("emp:", "dept_head:")) for a in r["read_principals"].split(";")
            )


def test_version_links_are_consistent(p5: tuple[Path, Any]) -> None:
    _, rows = p5
    links = {d: r["supersedes"] for d, r in rows.items() if r["supersedes"]}
    expected = {
        "DOC-020": "DOC-035",
        "DOC-022": "DOC-025",
        "DOC-140": "DOC-131",
        "DOC-141": "DOC-142",
        "DOC-168": "DOC-170",
        "DOC-155": "DOC-152",
    }
    assert expected.items() <= links.items()
    for new, old in links.items():
        a, b = rows[new], rows[old]
        assert a["policy_id"] == b["policy_id"] != ""
        assert int(a["policy_version"]) > int(b["policy_version"])
        if a["version_status"] == "approved_future":  # old version stays current until then
            assert b["version_status"] == "current"
            continue
        assert b["version_status"] == "superseded" and b["effective_to"]
        assert b["effective_to"] < a["effective_from"]


def test_earlier_documents_are_unchanged_by_the_expansion(
    p5: tuple[Path, Any], corpus_root: Path
) -> None:
    _, rows = p5
    with open(corpus_root / "metadata.csv", encoding="utf-8", newline="") as fh:
        p1 = {r["doc_id"]: r["sha256"] for r in csv.DictReader(fh)}
    assert {d: rows[d]["sha256"] for d in p1} == p1


def test_no_near_duplicate_documents(p5: tuple[Path, Any]) -> None:
    root, rows = p5
    cfg = load_settings().ingestion
    texts = {
        d: " ".join(b.text for b in parse_file(root / r["file"], cfg, None).blocks)
        for d, r in rows.items()
        if r["format"] != "scan"
    }
    assert near_duplicates(texts) == []


def test_generated_documents_agree_with_business_db(
    p5: tuple[Path, Any], business_db: Path
) -> None:
    root, rows = p5
    with open(root / rows["DOC-041"]["file"], encoding="utf-8", newline="") as fh:
        doc = list(csv.DictReader(fh))
    con = sqlite3.connect(business_db)
    try:
        n, credits = con.execute(
            "SELECT COUNT(*), SUM(service_credit_due = 'yes') FROM t_client_sla"
        ).fetchone()
        p1_met = con.execute(
            "SELECT COUNT(*) FROM t_it_tickets WHERE priority = 'P1' AND sla_met = 'yes'"
        ).fetchone()[0]
    finally:
        con.close()
    assert len(doc) == n and sum(r["Service Credit Due"] == "yes" for r in doc) == credits
    with open(root / rows["DOC-012"]["file"], encoding="utf-8", newline="") as fh:
        sla = [r for r in csv.DictReader(fh) if r["Priority"] == "P1"]
    assert sum(int(r["Within SLA"]) for r in sla) == p1_met
