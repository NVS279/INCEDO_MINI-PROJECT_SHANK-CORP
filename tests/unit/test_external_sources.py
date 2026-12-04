"""Real external references carry provenance and licence, and are never presented as policy."""

from __future__ import annotations

import csv

from shank_assistant.corpus.external import load_sources, notice
from shank_assistant.corpus.facts import DATA_DIR


def test_every_external_source_has_provenance() -> None:
    data = load_sources()
    assert "public domain" in data["licence"].lower() and data["retrieved"]
    for doc_id, s in data["sources"].items():
        assert s["url"].startswith("https://") and s["publisher"]
        assert len(s["source_sha256"]) == 64
        assert (DATA_DIR / "templates" / "external" / f"{doc_id}.md").is_file()
        n = notice(doc_id)
        assert "not a SHANK CORP policy" in n and s["url"] in n


def test_external_documents_are_marked_external_in_manifest() -> None:
    ids = set(load_sources()["sources"])
    with open(DATA_DIR / "metadata.csv", encoding="utf-8", newline="") as fh:
        rows = {r["doc_id"]: r for r in csv.DictReader(fh)}
    for doc_id in ids:
        r = rows[doc_id]
        assert r["synthetic"] == "false" and r["authority"] == "external_reference"
