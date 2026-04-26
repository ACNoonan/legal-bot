"""Lexical (BM25) search over a matter's chunks via FTS5.

This is half of the planned hybrid retrieval. The other half — dense
vector search via sqlite-vec — arrives with the embedding milestone. RRF
fusion sits on top of both.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from ..matters.manager import Matter
from ..storage import db

# FTS5 query operators that signal the user is using FTS5 syntax intentionally.
_FTS_OPERATORS = {"AND", "OR", "NOT", "NEAR"}
_FTS_RESERVED_CHARS = ('"', "(", ")", "*", ":", "^")


@dataclass(frozen=True)
class SearchHit:
    chunk_id: int
    document_id: str
    title: str | None
    raw_path: str | None
    section_path: str | None
    doc_class: str
    source_type: str
    content: str
    snippet: str
    score: float


class SearchError(ValueError):
    """Raised on FTS5 query syntax errors or empty queries."""


def _normalize_query(query: str) -> str:
    """Auto-quote whitespace-separated terms unless the user is using FTS5 syntax.

    ``"non-compete enforceability"`` → ``'"non-compete" "enforceability"'``
    (each token quoted as a phrase, terms joined with implicit AND).

    Hyphens, accents, and ``€`` survive correctly because each whole token is
    wrapped in double quotes — FTS5 treats the quoted string as a phrase and
    runs it through the tokenizer, which strips punctuation. Without quoting,
    a leading ``-`` would be interpreted as a negation operator.
    """
    if not query.strip():
        raise SearchError("empty query")
    if any(ch in query for ch in _FTS_RESERVED_CHARS):
        return query
    if any(token in _FTS_OPERATORS for token in query.split()):
        return query
    tokens = [t for t in query.split() if t]
    return " ".join(f'"{t}"' for t in tokens)


def search(
    matter: Matter,
    query: str,
    *,
    limit: int = 10,
    doc_class: str | None = None,
    source_type: str | None = None,
) -> list[SearchHit]:
    """Run BM25 search over the matter's chunks.

    ``limit`` caps result count. Filters are AND-combined when supplied.
    Results are ordered by relevance (lower BM25 score = more relevant).
    """
    if limit <= 0:
        raise SearchError("limit must be positive")

    fts_query = _normalize_query(query)

    sql = [
        """
        SELECT
            c.id              AS chunk_id,
            c.document_id     AS document_id,
            c.section_path    AS section_path,
            c.content         AS content,
            d.title           AS title,
            d.raw_path        AS raw_path,
            d.source_type     AS source_type,
            d.doc_class       AS doc_class,
            snippet(chunks_fts, 0, '«', '»', '…', 16) AS snippet,
            bm25(chunks_fts)  AS score
        FROM chunks_fts
        JOIN chunks    c ON c.id = chunks_fts.rowid
        JOIN documents d ON d.id = c.document_id
        WHERE chunks_fts MATCH ?
        """
    ]
    params: list[object] = [fts_query]
    if doc_class is not None:
        sql.append("AND d.doc_class = ?")
        params.append(doc_class)
    if source_type is not None:
        sql.append("AND d.source_type = ?")
        params.append(source_type)
    sql.append("ORDER BY score LIMIT ?")
    params.append(limit)

    conn = db.connect(matter.db_path)
    try:
        try:
            rows = conn.execute("\n".join(sql), params).fetchall()
        except sqlite3.OperationalError as e:
            raise SearchError(f"FTS5 query error: {e}") from e
    finally:
        conn.close()

    return [
        SearchHit(
            chunk_id=row["chunk_id"],
            document_id=row["document_id"],
            title=row["title"],
            raw_path=row["raw_path"],
            section_path=row["section_path"],
            doc_class=row["doc_class"],
            source_type=row["source_type"],
            content=row["content"],
            snippet=row["snippet"],
            score=row["score"],
        )
        for row in rows
    ]
