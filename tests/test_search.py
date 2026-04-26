"""Lexical search tests against the Pereira-Volnyx fixtures."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from legal_agent.ingest import text as text_ingest
from legal_agent.matters import manager as matters
from legal_agent.retrieval import lexical


@pytest.fixture
def populated_matter(pereira_volnyx_raw: Path) -> matters.Matter:
    m = matters.create("Pereira v. Volnyx")
    text_ingest.upload(m, pereira_volnyx_raw / "uploads/2023-08-offer-letter.txt")
    text_ingest.upload(m, pereira_volnyx_raw / "uploads/2023-08-employment-agreement.txt")
    text_ingest.upload(m, pereira_volnyx_raw / "uploads/2025-04-cease-and-desist.txt")
    text_ingest.upload(m, pereira_volnyx_raw / "uploads/2025-04-counsel-response.txt")
    text_ingest.upload(m, pereira_volnyx_raw / "emails/2024-q1-comp-plan-revision.eml")
    return m


def _fts_row_count(db_path: Path) -> int:
    conn = sqlite3.connect(db_path)
    try:
        return int(conn.execute("SELECT COUNT(*) FROM chunks_fts").fetchone()[0])
    finally:
        conn.close()


def test_triggers_keep_fts_in_sync(populated_matter: matters.Matter) -> None:
    """Every chunk row should be mirrored into chunks_fts via the AFTER INSERT trigger."""
    conn = sqlite3.connect(populated_matter.db_path)
    try:
        chunks = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    finally:
        conn.close()
    assert chunks > 0
    assert _fts_row_count(populated_matter.db_path) == chunks


def test_search_finds_non_competition_in_contract(populated_matter: matters.Matter) -> None:
    """The contract uses 'Non-Competition' (tokens non+competition)."""
    hits = lexical.search(populated_matter, "non-competition", limit=10)
    assert hits, "expected at least one hit for 'non-competition'"
    titles = {h.title for h in hits if h.title}
    assert any("employment-agreement" in t for t in titles)


def test_search_phrase_query_matches_specific_text(populated_matter: matters.Matter) -> None:
    hits = lexical.search(populated_matter, "Estatuto de los Trabajadores")
    assert hits, "counsel response should hit on 'Estatuto de los Trabajadores'"
    assert any("counsel-response" in (h.title or "") for h in hits)


def test_search_returns_snippet_with_highlight_markers(populated_matter: matters.Matter) -> None:
    hits = lexical.search(populated_matter, "Madrid", limit=5)
    assert hits
    assert any("«" in h.snippet and "»" in h.snippet for h in hits)


def test_search_respects_limit(populated_matter: matters.Matter) -> None:
    hits = lexical.search(populated_matter, "the", limit=3)  # common word, lots of matches
    assert len(hits) <= 3


def test_search_ranks_by_relevance(populated_matter: matters.Matter) -> None:
    """Lower BM25 score = more relevant; results should be sorted ascending."""
    hits = lexical.search(populated_matter, "non-compete", limit=10)
    scores = [h.score for h in hits]
    assert scores == sorted(scores)


def test_search_filter_by_source_type(populated_matter: matters.Matter) -> None:
    """Restricting source_type=email_paste should drop all upload hits."""
    hits = lexical.search(populated_matter, "commission", source_type="email_paste", limit=20)
    assert hits, "comp-plan email should match 'commission'"
    assert all(h.source_type == "email_paste" for h in hits)


def test_search_zero_results_returns_empty_list(populated_matter: matters.Matter) -> None:
    hits = lexical.search(populated_matter, "zzzzzqqqqxxxx-no-such-term")
    assert hits == []


def test_search_empty_query_raises(populated_matter: matters.Matter) -> None:
    with pytest.raises(lexical.SearchError, match="empty"):
        lexical.search(populated_matter, "   ")


def test_search_invalid_fts_syntax_raises(populated_matter: matters.Matter) -> None:
    """User-supplied FTS5 reserved chars are passed through; bad syntax should raise SearchError."""
    with pytest.raises(lexical.SearchError, match="FTS5"):
        lexical.search(populated_matter, '"unterminated')


def test_search_hyphenated_term_does_not_negate(populated_matter: matters.Matter) -> None:
    """Auto-quoting prevents the leading '-' in '-competition' from being parsed as FTS5 NOT."""
    # Without auto-quoting, FTS5 would parse 'non-competition Delaware' as
    # 'non' AND NOT 'competition' AND 'Delaware'. With auto-quoting, both
    # phrases must appear in the same chunk. Counsel-response §2 has both
    # 'post-contractual non-competition' and 'Delaware law' in the same paragraph.
    hits = lexical.search(populated_matter, "non-competition Delaware")
    assert hits
    titles = {h.title for h in hits if h.title}
    assert any("counsel-response" in t for t in titles)
