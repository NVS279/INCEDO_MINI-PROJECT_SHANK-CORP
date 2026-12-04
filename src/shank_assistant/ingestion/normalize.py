"""Text normalization with offset mapping.

Each block's text is normalized (Unicode NFKC, soft hyphens/ligatures removed, words split by a
line-break hyphen re-joined, whitespace collapsed) and the blocks are joined with blank lines
into one document string. Every block records its [start, end) span in that string, so a chunk
is always an exact slice of the document text and a verified quote can be mapped back to the
blocks — and therefore pages/rows/slides — it came from.
"""

from __future__ import annotations

import re
import unicodedata

from shank_assistant.ingestion.models import ParsedDocument

SEPARATOR = "\n\n"
_HYPHEN_BREAK = re.compile(r"(\w)-\n(\w)")
_WS = re.compile(r"\s+")


# Curly quotes and en/em dashes -> ASCII. Shared with quote verification so both sides of a
# quote match are normalised identically. Code points keep the source unambiguous:
# U+2018/2019 single quotes, U+201C/201D double quotes, U+2013/2014 en/em dashes.
ASCII_PUNCT = str.maketrans(
    {chr(0x2018): "'", chr(0x2019): "'", chr(0x201C): '"', chr(0x201D): '"'}
    | {chr(0x2013): "-", chr(0x2014): "-"}
)
SOFT_HYPHEN = chr(0x00AD)


def normalize_text(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).replace(SOFT_HYPHEN, "")
    t = t.translate(ASCII_PUNCT)
    t = _HYPHEN_BREAK.sub(r"\1\2", t)
    return _WS.sub(" ", t).strip()


def normalize(doc: ParsedDocument) -> ParsedDocument:
    parts: list[str] = []
    pos = 0
    kept = []
    for b in doc.blocks:
        b.text = normalize_text(b.text)
        if not b.text:
            continue
        if parts:
            pos += len(SEPARATOR)
        b.start, b.end = pos, pos + len(b.text)
        parts.append(b.text)
        pos = b.end
        kept.append(b)
    doc.blocks = kept
    doc.text = SEPARATOR.join(parts)
    return doc
