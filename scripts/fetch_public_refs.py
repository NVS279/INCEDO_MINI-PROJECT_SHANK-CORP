"""Re-fetch the public reference pages listed in data/external_sources.yaml for REVIEW.

Usage: python scripts/fetch_public_refs.py
Writes var/external_review/<doc>.html + <doc>.md and reports whether each page still has the
recorded sha256. It never overwrites the committed, reviewed copies in data/templates/external/
(a person compares and copies deliberately). Only public URLs from the registry are requested;
nothing from the internal corpus is sent.
"""

from __future__ import annotations

import hashlib
import urllib.request

from shank_assistant.core.config import PROJECT_ROOT
from shank_assistant.corpus.external import extract_main_text, load_sources


def main() -> int:
    out = PROJECT_ROOT / "var" / "external_review"
    out.mkdir(parents=True, exist_ok=True)
    data = load_sources()
    for doc_id, s in data["sources"].items():
        if not str(s["url"]).startswith("https://"):
            raise SystemExit(f"{doc_id}: only https URLs are fetched")
        headers = {"User-Agent": "corpus-reference-fetch/1.0"}
        req = urllib.request.Request(s["url"], headers=headers)  # noqa: S310 - https checked above
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - https URLs from registry
            raw = resp.read()
        digest = hashlib.sha256(raw).hexdigest()
        (out / f"{doc_id}.html").write_bytes(raw)
        (out / f"{doc_id}.md").write_text(
            extract_main_text(raw.decode("utf-8", errors="replace")), encoding="utf-8"
        )
        same = "unchanged" if digest == s["source_sha256"] else "CHANGED - review before copying"
        print(f"{doc_id} {len(raw):8d} bytes {same}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
