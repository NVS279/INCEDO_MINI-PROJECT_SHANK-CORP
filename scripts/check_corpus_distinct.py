"""Report near-duplicate document pairs in the generated corpus (parsed text, no OCR).

Usage: python scripts/check_corpus_distinct.py   (exit 1 if any pair is flagged)
Scans are compared on their source text when it is available (template/external scans)."""

from __future__ import annotations

import csv
import warnings
from pathlib import Path

from shank_assistant.core.config import PROJECT_ROOT, load_settings
from shank_assistant.corpus.build import source_elements
from shank_assistant.corpus.distinct import near_duplicates
from shank_assistant.corpus.markup import plain_lines
from shank_assistant.ingestion.parsers import parse_file


def main() -> int:
    warnings.simplefilter("ignore")
    cfg = load_settings().ingestion
    with open(PROJECT_ROOT / "data" / "metadata.csv", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    texts: dict[str, str] = {}
    for r in rows:
        if r["format"] == "scan":
            try:
                texts[r["doc_id"]] = "\n".join(plain_lines(source_elements(r["doc_id"])))
            except KeyError:  # generated (dataset) scan: aggregates by construction
                continue
        else:
            doc = parse_file(PROJECT_ROOT / Path(r["file"]), cfg, None)
            texts[r["doc_id"]] = " ".join(b.text for b in doc.blocks)
    pairs = near_duplicates(texts)
    print(f"compared {len(texts)} of {len(rows)} documents; flagged pairs: {len(pairs)}")
    for a, b, j, c in pairs:
        print(f"  {a} ~ {b}: jaccard={j} containment={c}")
    return 1 if pairs else 0


if __name__ == "__main__":
    raise SystemExit(main())
