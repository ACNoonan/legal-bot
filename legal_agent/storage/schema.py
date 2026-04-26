"""Per-matter SQLite schema.

Schema mirrors ``docs/plan.md``. Tables that downstream stages will populate
(parties, events, issues, etc.) are created up-front so we don't pay
migration cost when each stage lands. Cross-FK between issues and memos is
permissive in SQLite — references are validated at insert time when
``PRAGMA foreign_keys = ON``.
"""

from __future__ import annotations

SCHEMA_SQL = """
-- Matter metadata --------------------------------------------------------
CREATE TABLE IF NOT EXISTS matter (
    id                 TEXT PRIMARY KEY,
    name               TEXT NOT NULL,
    jurisdictions      TEXT,
    status             TEXT DEFAULT 'active',
    timeline_locked_at TEXT,
    created_at         TEXT DEFAULT (datetime('now')),
    updated_at         TEXT DEFAULT (datetime('now'))
);

-- Parties ----------------------------------------------------------------
CREATE TABLE IF NOT EXISTS parties (
    id              TEXT PRIMARY KEY,
    matter_id       TEXT REFERENCES matter(id),
    name            TEXT NOT NULL,
    role            TEXT,
    aliases         TEXT,
    is_representing INTEGER DEFAULT 0,
    notes           TEXT,
    created_at      TEXT DEFAULT (datetime('now'))
);

-- Documents (metadata; raw bytes on filesystem) --------------------------
CREATE TABLE IF NOT EXISTS documents (
    id                 TEXT PRIMARY KEY,
    matter_id          TEXT REFERENCES matter(id),
    doc_class          TEXT NOT NULL,
    source_type        TEXT NOT NULL,
    raw_path           TEXT,
    fetch_url          TEXT,
    fetch_date         TEXT,
    canonical_citation TEXT,
    title              TEXT,
    court              TEXT,
    jurisdiction       TEXT,
    decided_date       TEXT,
    doc_metadata       TEXT,
    created_at         TEXT DEFAULT (datetime('now'))
);

-- Chunks -----------------------------------------------------------------
CREATE TABLE IF NOT EXISTS chunks (
    id              INTEGER PRIMARY KEY,
    document_id     TEXT REFERENCES documents(id),
    content         TEXT NOT NULL,
    section_path    TEXT,
    start_offset    INTEGER,
    end_offset      INTEGER,
    chunk_index     INTEGER,
    token_count     INTEGER,
    summary_prefix  TEXT,
    created_at      TEXT DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS chunks_document ON chunks(document_id);

-- FTS5 lexical index over chunks (external-content table backed by chunks).
-- Triggers below keep chunks_fts in sync with chunks on insert/update/delete.
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    content,
    section_path,
    content=chunks,
    content_rowid=id
);

CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
    INSERT INTO chunks_fts(rowid, content, section_path)
    VALUES (new.id, new.content, new.section_path);
END;

CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, content, section_path)
    VALUES ('delete', old.id, old.content, old.section_path);
END;

CREATE TRIGGER IF NOT EXISTS chunks_au AFTER UPDATE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, content, section_path)
    VALUES ('delete', old.id, old.content, old.section_path);
    INSERT INTO chunks_fts(rowid, content, section_path)
    VALUES (new.id, new.content, new.section_path);
END;

-- Timeline ---------------------------------------------------------------
CREATE TABLE IF NOT EXISTS events (
    id                INTEGER PRIMARY KEY,
    matter_id         TEXT REFERENCES matter(id),
    event_date        TEXT,
    date_precision    TEXT,
    date_end          TEXT,
    description       TEXT NOT NULL,
    actor_party_ids   TEXT,
    source_doc_id     TEXT REFERENCES documents(id),
    source_chunk_id   INTEGER REFERENCES chunks(id),
    source_span       TEXT,
    confidence        TEXT,
    confirmed_by_user INTEGER DEFAULT 0,
    user_notes        TEXT,
    created_at        TEXT DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS events_matter_date ON events(matter_id, event_date);

-- Memos (issue research; created before issues so the FK column on issues
-- has a target table when DDL is read top-to-bottom).
CREATE TABLE IF NOT EXISTS memos (
    id              INTEGER PRIMARY KEY,
    matter_id       TEXT REFERENCES matter(id),
    issue_id        INTEGER,
    query           TEXT NOT NULL,
    content         TEXT NOT NULL,
    citations_used  TEXT,
    unresolved      TEXT,
    model           TEXT,
    created_at      TEXT DEFAULT (datetime('now'))
);

-- Issues -----------------------------------------------------------------
CREATE TABLE IF NOT EXISTS issues (
    id                  INTEGER PRIMARY KEY,
    matter_id           TEXT REFERENCES matter(id),
    triggering_event_id INTEGER REFERENCES events(id),
    related_event_ids   TEXT,
    title               TEXT NOT NULL,
    framing             TEXT NOT NULL,
    jurisdiction        TEXT,
    legal_area          TEXT,
    posture             TEXT,
    status              TEXT DEFAULT 'open',
    research_memo_id    INTEGER REFERENCES memos(id),
    priority            INTEGER,
    stale               INTEGER DEFAULT 0,
    created_at          TEXT DEFAULT (datetime('now'))
);

-- Citation graph ---------------------------------------------------------
CREATE TABLE IF NOT EXISTS citations (
    id                       INTEGER PRIMARY KEY,
    from_chunk_id            INTEGER REFERENCES chunks(id),
    to_document_id           TEXT REFERENCES documents(id),
    citation_text            TEXT NOT NULL,
    citation_type            TEXT,
    verified_status          TEXT,
    verified_at              TEXT,
    courtlistener_cluster_id INTEGER
);

-- Free-form facts --------------------------------------------------------
CREATE TABLE IF NOT EXISTS facts (
    id          INTEGER PRIMARY KEY,
    matter_id   TEXT REFERENCES matter(id),
    category    TEXT NOT NULL,
    content     TEXT NOT NULL,
    source      TEXT,
    created_at  TEXT DEFAULT (datetime('now'))
);

-- Clarifications --------------------------------------------------------
CREATE TABLE IF NOT EXISTS clarifications (
    id          INTEGER PRIMARY KEY,
    matter_id   TEXT REFERENCES matter(id),
    field       TEXT NOT NULL,
    question    TEXT NOT NULL,
    answer      TEXT,
    status      TEXT DEFAULT 'open',
    created_at  TEXT DEFAULT (datetime('now')),
    answered_at TEXT
);

-- Standing briefs -------------------------------------------------------
CREATE TABLE IF NOT EXISTS standing_briefs (
    id                    INTEGER PRIMARY KEY,
    matter_id             TEXT REFERENCES matter(id),
    representing_party_id TEXT REFERENCES parties(id),
    content               TEXT NOT NULL,
    timeline_snapshot     TEXT,
    issues_covered        TEXT,
    citations_used        TEXT,
    unresolved            TEXT,
    model                 TEXT,
    superseded_by         INTEGER REFERENCES standing_briefs(id),
    created_at            TEXT DEFAULT (datetime('now'))
);
"""
