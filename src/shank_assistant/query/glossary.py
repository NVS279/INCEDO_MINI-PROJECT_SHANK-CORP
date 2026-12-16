"""Enterprise glossary / acronym expansion (data/glossary.yaml).

Why: a question says "MTTR", the document says "mean time to restore", or the reverse. Dense
vectors handle some synonyms, BM25 none. Expansion adds the glossary's short meaning to the
SPARSE query only (extra OR terms) and to the plan's trace; the user's words are never removed,
so an exact-identifier match is never lost (spec 02-B "glossary expansion for acronyms").

Matching is deterministic: upper-case acronyms (MFA, Sev1, EL) match case-sensitively as whole
words, multi-word terms ("per diem", "corporate card") case-insensitively.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from shank_assistant.core.config import PROJECT_ROOT

GLOSSARY_FILE = PROJECT_ROOT / "data" / "glossary.yaml"


@dataclass(frozen=True)
class Expansion:
    term: str
    meaning: str  # short form: the definition up to the first ':' or '.'


def _short(definition: str) -> str:
    head = re.split(r"[:.;(]", definition, maxsplit=1)[0]
    return head.strip()


@lru_cache(maxsize=4)
def load_glossary(path: Path = GLOSSARY_FILE) -> tuple[tuple[str, str, re.Pattern[str]], ...]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out = []
    for term, definition in (data.get("terms") or {}).items():
        term = str(term)
        acronym = term.isupper() or bool(re.fullmatch(r"[A-Z][a-z]*\d+|[A-Z]{2,}[a-z]?", term))
        flags = 0 if acronym else re.I
        variants = [re.escape(term)]
        if "/" in term:  # "P1/P2/P3/P4" -> each token
            variants = [re.escape(x) for x in term.split("/")]
        pat = re.compile(r"(?<![\w-])(?:" + "|".join(variants) + r")(?![\w-])", flags)
        out.append((term, _short(str(definition)), pat))
    return tuple(out)


def expand(question: str, path: Path = GLOSSARY_FILE) -> list[Expansion]:
    """Glossary terms found in the question (in glossary order, no duplicates)."""
    return [Expansion(t, m) for t, m, pat in load_glossary(path) if pat.search(question)]
