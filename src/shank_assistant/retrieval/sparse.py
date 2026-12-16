"""SQLite FTS5 / BM25 sparse retrieval with authorization INSIDE the query (ADR 0014).

Why a sparse branch: dense vectors capture meaning but blur exact tokens - exception codes
(EXC-03), plan codes (SUP-SLV), project IDs (PRJ-006), section numbers (7.2) and acronyms
(MTTR, RCA). BM25 scores exact term overlap and is cheap (SQLite is already the catalog).

Index: one FTS5 table per index revision, `fts_<revision>`, built in the same step as the Qdrant
collection from the same published chunks and the same contextual input (title > section +
text). A query uses only the table of the ACTIVE revision; if it is missing or its row count
differs from the active index, the sparse branch fails closed (`IndexInconsistent`).

Authorization: the MATCH query is joined to the authoritative `documents` catalog row and filtered
in SQL - published, known classification, read principal held, no deny principal, effective date
window - with every user value BOUND as a parameter. Unauthorized chunks are never scored, so
they never reach fusion, the reranker or the model. The FTS expression itself is built only from
double-quoted alphanumeric tokens (`build_match`), so user text cannot inject FTS5 syntax.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

import sqlalchemy as sa
from sqlalchemy import Engine

from shank_assistant.auth.identity import UserContext
from shank_assistant.core.errors import ResourceUnavailable
from shank_assistant.indexing.fts import fts_count, table_name
from shank_assistant.retrieval.as_of import TemporalScope

_TOKEN = re.compile(r"[A-Za-z0-9]+")
# Identifiers / codes / section numbers kept as exact PHRASES: EXC-03, SUP-SLV, PRJ-006, 7.2,
# POL-FIN-EXPENSE, FY2026-27, Sev1, L3, SCE-0021.
_IDENT = re.compile(
    r"\b(?:[A-Za-z]{2,}[-/][A-Za-z0-9]+(?:[-/][A-Za-z0-9]+)*|\d+(?:\.\d+)+|[A-Za-z]+\d+[A-Za-z0-9]*)\b"
)
STOPWORDS = frozenset(
    [
        "a",
        "about",
        "above",
        "after",
        "again",
        "all",
        "also",
        "am",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "both",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "doing",
        "down",
        "during",
        "each",
        "few",
        "for",
        "from",
        "further",
        "had",
        "has",
        "have",
        "having",
        "he",
        "her",
        "here",
        "hers",
        "him",
        "his",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "itself",
        "just",
        "me",
        "more",
        "most",
        "my",
        "no",
        "nor",
        "not",
        "now",
        "of",
        "off",
        "on",
        "once",
        "only",
        "or",
        "other",
        "our",
        "out",
        "over",
        "own",
        "same",
        "she",
        "should",
        "so",
        "some",
        "such",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "to",
        "too",
        "under",
        "until",
        "up",
        "very",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "whom",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
        "yours",
        "tell",
        "please",
        "give",
        "show",
        "say",
        "says",
        "said",
        "according",
    ]
)


class IndexInconsistent(ResourceUnavailable):
    """Sparse and dense indexes disagree (missing table, wrong revision or row count)."""

    code = "index_inconsistent"


def keyword_terms(text: str) -> list[str]:
    """Lower-cased content tokens (stopwords removed), in order, without duplicates."""
    seen: dict[str, None] = {}
    for tok in _TOKEN.findall(text):
        t = tok.lower()
        if t not in STOPWORDS and (len(t) > 1 or t.isdigit()):
            seen.setdefault(t, None)
    return list(seen)


def identifiers(text: str) -> list[str]:
    """Exact identifiers / codes / section numbers in the query (kept verbatim)."""
    return list(dict.fromkeys(m.group(0) for m in _IDENT.finditer(text)))


def build_match(text: str, extra_terms: list[str] | None = None) -> str:
    """Safe FTS5 expression: OR of quoted tokens plus quoted phrases for identifiers.

    Only [A-Za-z0-9] tokens are emitted, each wrapped in double quotes, so FTS5 operators, column
    filters or quotes in user text can never change the query structure."""
    parts = [f'"{t}"' for t in keyword_terms(text)]
    for ident in identifiers(text):
        toks = [t.lower() for t in _TOKEN.findall(ident)]
        if len(toks) > 1:
            parts.append('"' + " ".join(toks) + '"')  # phrase = adjacent tokens, exact order
    for term in extra_terms or []:
        parts.extend(f'"{t}"' for t in keyword_terms(term))
    return " OR ".join(dict.fromkeys(parts))


@dataclass(frozen=True)
class SparseHit:
    chunk_id: str
    doc_id: str
    score: float  # higher is better (negated bm25)


class SparseIndex:
    """BM25 search over the active revision's FTS table, authorized inside the SQL."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self._verified: tuple[str, int] | None = None

    def verify(self, revision: str, expected_rows: int) -> None:
        """Fail closed unless the FTS table matches the active dense index exactly."""
        if self._verified == (revision, expected_rows):
            return
        n = fts_count(self.engine, revision)
        if n is None or n != expected_rows:
            raise IndexInconsistent(
                f"sparse index for revision {revision} has {n} rows, expected {expected_rows}"
            )
        self._verified = (revision, expected_rows)

    def search(
        self,
        revision: str,
        match: str,
        user: UserContext,
        scope: TemporalScope,
        limit: int,
    ) -> tuple[list[SparseHit], float]:
        if not match:
            return [], 0.0
        name = table_name(revision)
        principals = sorted(user.principals)
        as_of = scope.as_of.isoformat()
        start = (scope.range_start or scope.as_of).isoformat()
        # `name` is fts_<hex revision> (validated in table_name); every user value is bound.
        sql = sa.text(
            f"""
            SELECT f.chunk_id, f.doc_id, -bm25({name}) AS score
            FROM {name} AS f
            JOIN documents AS d ON d.doc_id = f.doc_id
            WHERE {name} MATCH :match
              AND d.lifecycle = 'published'
              AND d.classification != 'unknown'
              AND EXISTS (SELECT 1 FROM json_each(d.read_principals) AS rp
                          WHERE rp.value IN :principals)
              AND NOT EXISTS (SELECT 1 FROM json_each(d.deny_principals) AS dp
                              WHERE dp.value IN :principals)
              AND (d.effective_from IS NULL OR d.effective_from = ''
                   OR d.effective_from <= :as_of)
              AND (:compare = 1 OR d.effective_to IS NULL OR d.effective_to = ''
                   OR d.effective_to >= :start)
            ORDER BY score DESC
            LIMIT :limit
            """  # noqa: S608
        ).bindparams(sa.bindparam("principals", expanding=True))
        t = time.perf_counter()
        with self.engine.connect() as conn:
            rows = conn.execute(
                sql,
                {
                    "match": match,
                    "principals": principals,
                    "as_of": as_of,
                    "start": start,
                    "compare": int(scope.compare),
                    "limit": limit,
                },
            ).all()
        ms = (time.perf_counter() - t) * 1000
        return [SparseHit(r[0], r[1], float(r[2])) for r in rows], ms
