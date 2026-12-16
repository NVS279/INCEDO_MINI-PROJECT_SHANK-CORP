"""Generate the cumulative corpus (P1=20, P2=40, P3=63, P5=180 plan items) and data/metadata.csv.

Thin CLI over corpus.build."""

from __future__ import annotations

import sys

from shank_assistant.corpus.build import build_corpus


def main() -> int:
    phase = sys.argv[1] if len(sys.argv) > 1 else "P5"
    result = build_corpus(phase)
    for e in result.errors:
        print("ERROR:", e)
    by_fmt: dict[str, int] = {}
    for r in result.rows:
        by_fmt[r["format"]] = by_fmt.get(r["format"], 0) + 1
    print(
        f"{phase}: generated {len(result.rows)} documents; formats={dict(sorted(by_fmt.items()))}"
    )
    if result.errors:
        print("metadata.csv NOT written (fix errors and rerun)")
        return 1
    print("wrote data/metadata.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
