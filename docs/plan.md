# Personal Legal Agent — MVP Plan

## Goal

Personal, CLI-first research agent for one active legal matter at a time. The system mirrors how a lawyer organizes a new matter: ingest the user's documents and free text, build a strict event timeline, identify all parties and the one being represented, spot legal issues against the timeline in chronological order, agentically research authorities for each issue, and produce a "where you stand today" standing brief written from the representing party's posture. Citation-grounded throughout, never legal advice.

---

## Status (Working Doc — last updated 2026-04-26)

This section is a snapshot of where the implementation actually stands. The rest of this document is the future-tense design; this section is the present-tense reality. Update on every meaningful change.

### Implemented

- **Matter lifecycle.** `matter create / list / switch`; active-matter pointer in `~/.legal-agent/state.toml`; `LEGAL_AGENT_HOME` env var for test isolation.
- **Storage.** Full per-matter SQLite schema (matter, parties, documents, chunks, chunks_fts + sync triggers, events, memos, issues, citations, facts, clarifications, standing_briefs). Filesystem layout: `~/.legal-agent/matters/{id}/{matter.db, raw/{uploads,emails,authorities,web}, exports}`.
- **Intake.** `intake upload` for `.txt`, `.md`, `.eml` — copies file under `raw/`, runs interim chunker, inserts `documents` + `chunks` rows.
- **Lexical search.** `legal-agent search "<query>"` with auto-quoted terms (so hyphens don't trigger FTS5 NOT), `--doc-class` / `--source-type` filters, snippet highlighting via FTS5 `snippet()`, sorted by BM25.
- **LLM tool-call layer.** `legal_agent/llm/extract.py` provides a generic `extract_list(client, item_model, ...)` that wraps any Pydantic model as a forced `record_items` tool, validates each item, and feeds validation errors back as `tool_result` errors with `is_error=true` for up to N retries. No higher-level RAG framework — direct anthropic SDK + Pydantic.
- **Event extraction.** `timeline build` runs LLM extraction over a single document (or all user-fact docs) and inserts `events` rows with source-anchoring (`source_chunk_id` + JSON `source_span = {start_offset, end_offset, quote}`). Unanchored quotes are persisted with confidence downgraded to `inferred` so the user can review. `timeline show` prints the chronological table.
- **Test fixtures.** Pereira v. Volnyx synthetic matter at `tests/fixtures/matters/pereira-volnyx/` — 9 text/email/markdown documents, 2 generated images (WhatsApp screenshot + phone-photo of contract), ground-truth timeline JSON with 19 events + 2 disputed alternatives + engineered edge cases (date conflicts, single-source events, fictitious citation, footnote carve-out).
- **Test suite.** 33 pytest tests covering matter lifecycle, intake, FTS triggers, search behavior, and event extraction with a mocked Anthropic client. No live API calls in tests.

### Interim / placeholder

- **Chunker is paragraph-based with a character cap.** The plan calls for 512-token, section-aware, footnote-with-parent, SAC-prefixed chunks measured by the embedding tokenizer. That arrives with the embedding milestone.
- **No semantic search yet.** sqlite-vec is not yet wired in; only BM25 lexical retrieval is live.
- **No PDF / image / .docx parsing yet.** Only `.txt` / `.md` / `.eml` ingest. Images are rejected with a clear error.
- **No prompt caching, Files API, or Citations feature live.** Schema and helpers are designed to support them, but nothing currently sends document blocks via Files API or enables Citations.

### Not started

- Party extraction (M4)
- Issue spotting (M5)
- Source connectors / `ingest fetch` for CourtListener, GovInfo, Federal Register, Congress.gov, SEC EDGAR, Regulations.gov, Delaware Code, BOE, EUR-Lex, and Spanish autonomous-region gazettes (M6)
- Per-issue research with the full citation-verification pipeline (M7)
- Standing brief generation (M8)
- Follow-up `ask` mode + Presidio redaction + reranking + evals (M9)

### Quickstart (current state)

```bash
git clone https://github.com/ACNoonan/legal-bot.git && cd legal-bot
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest                                            # 33 tests, no API calls

# Optional: timeline build needs a key
export ANTHROPIC_API_KEY=sk-ant-...

# Round-trip a test matter
.venv/bin/legal-agent matter create "Smoke"
.venv/bin/legal-agent intake upload tests/fixtures/matters/pereira-volnyx/raw/uploads/2023-08-employment-agreement.txt
.venv/bin/legal-agent search "non-competition"
.venv/bin/legal-agent timeline build
.venv/bin/legal-agent timeline show
```

### Next decision point

The user-chosen next step is one of:

- **Party extraction (M4).** Same tool-call pattern as event extraction; reuses the LLM helper. Continues the timeline-first pipeline.
- **Section-aware chunker + Anthropic Files API + image / PDF / docx parsing.** Improves retrieval quality (the "Madrid commission" zero-result finding shows the current chunker is a real cap), unblocks more document types, and lays the cache-friendly groundwork for research synthesis.

---

## Primary Workflow

The agent runs an explicit, stepwise intake pipeline before any open-ended Q&A is available.

```
1. INTAKE
   User provides files (PDF, email threads, contracts, correspondence)
   and free text. Agent ingests into matter storage. No analysis yet.

2. TIMELINE CONSTRUCTION
   Agent extracts dated events from the corpus. Each event records:
   date (with precision), description, actors, source span (which doc
   + offsets), and confidence. User reviews, edits, confirms, locks.
   The locked timeline is the canonical narrative.

3. PARTY IDENTIFICATION
   Agent extracts parties from timeline + documents and clusters
   name variants. User confirms canonical names and roles, then
   designates exactly one REPRESENTING PARTY. All downstream framing
   speaks from that party's posture.

4. ISSUE SPOTTING (per event, in chronological order)
   For each confirmed event or event cluster, agent identifies legal
   questions the event triggers or affects (contract formation,
   breach, SOL anchors, notice, jurisdictional hooks, etc.), framed
   from the representing party's posture. User reviews and prioritizes.

5. AGENTIC RESEARCH (per issue)
   Hybrid retrieval over matter + authorities. Agent fetches additional
   authorities via connectors when matter context is insufficient. Each
   issue resolves to a verified-citation memo or "insufficient support"
   with suggested searches.

6. STANDING BRIEF
   Synthesize timeline + issues + research from the representing party's
   perspective: posture summary, timeline at a glance, ranked issues with
   current best read, exposure and leverage, deadlines and SOL clocks,
   ranked open questions. Every claim cited.

7. FOLLOW-UP (ask mode)
   User asks targeted questions; agent answers grounded in the populated
   matter state plus fresh retrieval as needed.
```

Steps 1–6 are the deterministic intake pipeline. Step 7 is the long-tail Q&A loop that operates on top of a populated matter.

## Principles

- **Research memo, not advice.** Every substantive claim cites matter evidence or a retrieved authority. Insufficient support → say so and suggest what to search.
- **Timeline is canonical.** Once locked, all downstream reasoning anchors to it. No legal claim rests on undated facts.
- **Representing party is explicit.** The agent never speaks neutrally once a representing party is designated. Adverse facts surface as exposure, not omission.
- **User facts, authorities, and AI outputs never mix.** Model-generated summaries are stored in a separate class and never treated as source truth.
- **Citation grounding is verified, not assumed.** Every citation is machine-checked against source databases before being shown.
- **Ambiguity is surfaced, not papered over.** When jurisdiction, timeline, governing law, or procedural posture is materially missing, the agent asks — it does not guess.

---

## Architecture

```
User (CLI)
  │
  ├─► MatterManager
  │     ├─► IntakeStore          (raw user docs + free-text snippets)
  │     ├─► Timeline             (dated events, sources, confidence)
  │     ├─► PartyRegistry        (parties + representing_party flag)
  │     ├─► IssueLedger          (legal questions tied to events)
  │     ├─► AuthorityCorpus      (fetched + uploaded legal materials)
  │     ├─► FactProfile          (free-form atomic facts that don't fit events)
  │     └─► ClarificationLedger  (open questions to user)
  │
  ├─► IngestionPipeline
  │     ├─ Parse structure (PDF, HTML, plain text, email threads, images)
  │     ├─ Vision-based image extraction (WhatsApp screenshots, contract photos)
  │     ├─ Section-aware chunking (512-token, hierarchical, SAC-prefixed)
  │     ├─ Metadata extraction
  │     ├─ FTS5 indexing (lexical / BM25)
  │     ├─ Embedding + sqlite-vec indexing (semantic)
  │     └─ Event candidate extraction → Timeline staging
  │
  ├─► HybridRetrieval
  │     ├─ BM25 via FTS5
  │     ├─ Dense vector via sqlite-vec
  │     ├─ Reciprocal Rank Fusion (k=60)
  │     └─ Cross-encoder reranking (optional)
  │
  ├─► IntakeAgents
  │     ├─ EventExtractor        (per-chunk LLM → event candidates)
  │     ├─ PartyExtractor        (NER + LLM, alias clustering)
  │     └─ IssueSpotter          (per-event LLM, posture-framed)
  │
  ├─► ResearchAgent (per-issue worker)
  │     ├─ Iterative retrieval (matter + connectors)
  │     ├─ CitationVerifier (eyecite → CourtListener → NLI entailment)
  │     └─ PIIRedactor (Presidio, placeholder mapping)
  │
  ├─► StandingBriefGenerator
  │     └─ Timeline + issues + research → posture-framed brief
  │       for the representing party
  │
  └─► AskMode (follow-up)
        └─ Grounded Q&A over the populated matter state
```

---

## Storage Architecture

### Design Decisions

- **sqlite-vec + FTS5 in a single `.db` file per matter.** Single-file portability, zero infrastructure, built-in BM25, published hybrid search patterns with RRF fusion. ChromaDB is ruled out (no built-in BM25). LanceDB is an alternative only if the corpus exceeds what sqlite-vec handles comfortably.
- **Raw files on filesystem, metadata + chunks + embeddings in SQLite.**
- **Citation graph as a first-class data structure.**
- **Timeline, parties, and issues are first-class tables**, not buckets inside a generic facts blob.

### SQLite Schema (per matter)

```sql
-- Matter metadata
CREATE TABLE matter (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    jurisdictions TEXT,           -- JSON array
    status      TEXT DEFAULT 'active',
    timeline_locked_at TEXT,      -- once set, downstream stages may run
    created_at  TEXT DEFAULT (datetime('now')),
    updated_at  TEXT DEFAULT (datetime('now'))
);

-- Parties involved in the matter
CREATE TABLE parties (
    id              TEXT PRIMARY KEY,
    matter_id       TEXT REFERENCES matter(id),
    name            TEXT NOT NULL,
    role            TEXT,             -- 'individual' | 'company' | 'agency' | 'court' | 'other'
    aliases         TEXT,             -- JSON array of name variants
    is_representing INTEGER DEFAULT 0,-- exactly one party should have = 1
    notes           TEXT,
    created_at      TEXT DEFAULT (datetime('now'))
);

-- Timeline of events
CREATE TABLE events (
    id                INTEGER PRIMARY KEY,
    matter_id         TEXT REFERENCES matter(id),
    event_date        TEXT,           -- ISO 8601; NULL allowed for unknown
    date_precision    TEXT,           -- 'day' | 'month' | 'year' | 'range' | 'unknown'
    date_end          TEXT,           -- if precision = 'range'
    description       TEXT NOT NULL,
    actor_party_ids   TEXT,           -- JSON array of party IDs
    source_doc_id     TEXT REFERENCES documents(id),
    source_chunk_id   INTEGER REFERENCES chunks(id),
    source_span       TEXT,           -- JSON: {start_offset, end_offset, quote}
    confidence        TEXT,           -- 'asserted' | 'inferred' | 'disputed'
    confirmed_by_user INTEGER DEFAULT 0,
    user_notes        TEXT,
    created_at        TEXT DEFAULT (datetime('now'))
);

CREATE INDEX events_matter_date ON events(matter_id, event_date);

-- Legal issues spotted against events
CREATE TABLE issues (
    id                  INTEGER PRIMARY KEY,
    matter_id           TEXT REFERENCES matter(id),
    triggering_event_id INTEGER REFERENCES events(id),  -- nullable; some span multiple
    related_event_ids   TEXT,        -- JSON array for cross-event issues
    title               TEXT NOT NULL,
    framing             TEXT NOT NULL,    -- "Did X breach the contract on Y?"
    jurisdiction        TEXT,
    legal_area          TEXT,             -- 'contract' | 'employment' | 'tort' | etc.
    posture             TEXT,             -- framed from representing party's view
    status              TEXT DEFAULT 'open', -- 'open' | 'researched' | 'unresolvable' | 'na'
    research_memo_id    INTEGER REFERENCES memos(id),
    priority            INTEGER,          -- 1 = highest impact on representing party
    stale               INTEGER DEFAULT 0,-- set when timeline/parties change
    created_at          TEXT DEFAULT (datetime('now'))
);

-- Raw documents (metadata; actual files on disk)
CREATE TABLE documents (
    id                 TEXT PRIMARY KEY,
    matter_id          TEXT REFERENCES matter(id),
    doc_class          TEXT NOT NULL,    -- 'user_fact' | 'authority' | 'ai_output'
    source_type        TEXT NOT NULL,    -- 'upload' | 'image_upload' | 'email_paste' | 'courtlistener' | 'govinfo' | 'fed_register' | 'congress' | 'edgar' | 'regulations_gov' | 'delcode' | 'boe' | 'eurlex' | 'spain_regional' | 'web'
    source_subtype     TEXT,             -- regional/sub-source tag (e.g. 'dogc', 'boja', 'bopv', 'dogv', 'bocm', 'dog', 'boa', 'bon', 'borm') for spain_regional; 'cfr', 'uscode', 'fr' for govinfo; etc.
    raw_path           TEXT,             -- relative path under {matter_dir}/raw/
    fetch_url          TEXT,
    fetch_date         TEXT,
    canonical_citation TEXT,
    title              TEXT,
    court              TEXT,
    jurisdiction       TEXT,
    decided_date       TEXT,
    doc_metadata       TEXT,             -- JSON
    created_at         TEXT DEFAULT (datetime('now'))
);

-- Chunks with section-aware boundaries
CREATE TABLE chunks (
    id              INTEGER PRIMARY KEY,
    document_id     TEXT REFERENCES documents(id),
    content         TEXT NOT NULL,
    section_path    TEXT,
    start_offset    INTEGER,
    end_offset      INTEGER,
    chunk_index     INTEGER,
    token_count     INTEGER,
    summary_prefix  TEXT,                -- SAC document-level summary
    created_at      TEXT DEFAULT (datetime('now'))
);

-- FTS5 index for BM25 lexical search
CREATE VIRTUAL TABLE chunks_fts USING fts5(
    content, section_path,
    content=chunks, content_rowid=id
);

-- sqlite-vec index for dense vector search
-- (created via sqlite-vec API; embeddings linked to chunk IDs)

-- Citation graph
CREATE TABLE citations (
    id                       INTEGER PRIMARY KEY,
    from_chunk_id            INTEGER REFERENCES chunks(id),
    to_document_id           TEXT REFERENCES documents(id),
    citation_text            TEXT NOT NULL,
    citation_type            TEXT,        -- 'case' | 'statute' | 'regulation' | 'secondary'
    verified_status          TEXT,        -- 'verified' | 'not_found' | 'ambiguous' | 'invalid' | NULL
    verified_at              TEXT,
    courtlistener_cluster_id INTEGER
);

-- Free-form atomic facts that don't fit events/parties/issues
CREATE TABLE facts (
    id          INTEGER PRIMARY KEY,
    matter_id   TEXT REFERENCES matter(id),
    category    TEXT NOT NULL,    -- 'fact' | 'governing_law' | 'forum_clause' | 'other'
    content     TEXT NOT NULL,
    source      TEXT,
    created_at  TEXT DEFAULT (datetime('now'))
);

-- Clarification ledger (open questions to the user)
CREATE TABLE clarifications (
    id          INTEGER PRIMARY KEY,
    matter_id   TEXT REFERENCES matter(id),
    field       TEXT NOT NULL,    -- 'jurisdiction' | 'timeline_gap' | 'governing_law' | etc.
    question    TEXT NOT NULL,
    answer      TEXT,
    status      TEXT DEFAULT 'open',  -- 'open' | 'answered' | 'assumed'
    created_at  TEXT DEFAULT (datetime('now')),
    answered_at TEXT
);

-- Issue research memos (AI outputs, explicitly separated)
CREATE TABLE memos (
    id              INTEGER PRIMARY KEY,
    matter_id       TEXT REFERENCES matter(id),
    issue_id        INTEGER REFERENCES issues(id), -- usually set; ask-mode memos may be NULL
    query           TEXT NOT NULL,
    content         TEXT NOT NULL,
    citations_used  TEXT,             -- JSON
    unresolved      TEXT,             -- JSON
    model           TEXT,
    created_at      TEXT DEFAULT (datetime('now'))
);

-- Standing briefs (posture-framed synthesis)
CREATE TABLE standing_briefs (
    id                    INTEGER PRIMARY KEY,
    matter_id             TEXT REFERENCES matter(id),
    representing_party_id TEXT REFERENCES parties(id),
    content               TEXT NOT NULL,
    timeline_snapshot     TEXT,        -- JSON: event IDs covered + lock marker
    issues_covered        TEXT,        -- JSON array of issue IDs
    citations_used        TEXT,        -- JSON
    unresolved            TEXT,        -- JSON: open questions, missing facts
    model                 TEXT,
    superseded_by         INTEGER REFERENCES standing_briefs(id),
    created_at            TEXT DEFAULT (datetime('now'))
);
```

### Filesystem Layout (per matter)

```
~/.legal-agent/matters/{matter_id}/
├── matter.db            # SQLite database (schema above)
├── raw/
│   ├── uploads/         # User-provided PDFs, docs
│   ├── emails/          # Pasted email threads (.txt)
│   ├── authorities/     # Fetched court opinions, statutes
│   └── web/             # Allowlisted web fetches
└── exports/             # Generated memos, standing briefs, reports
```

---

## Timeline Construction

The timeline is the canonical narrative; everything downstream depends on it.

### Pipeline

1. **Extract candidates.** Per chunk, a structured-output LLM call produces `{date, date_precision, description, actor_names, source_span, confidence}` tuples. spaCy NER on dates serves as a sanity check; LLM/NER disagreements are flagged.
2. **Normalize and dedupe.** The same event mentioned across multiple documents merges into one event with accumulated sources. Date conflicts are surfaced, never auto-resolved.
3. **User review (`timeline review`).** Walks the user through events in date order. User confirms, edits, splits, merges, or discards. Confirmed events are marked `confirmed_by_user = 1`.
4. **Lock (`timeline lock`).** Sets `matter.timeline_locked_at`. Downstream stages (issue spotting, research, brief) require a locked timeline.
5. **Re-review on append.** Events added after lock mark dependent issues `stale = 1` until re-evaluated.

### Date Handling

- ISO 8601 with `date_precision`. "Sometime in summer 2024" → `event_date='2024-07-01'`, `date_precision='range'`, `date_end='2024-09-30'`.
- "Unknown" is a valid value. The agent must not silently fill it.
- Time zones are not modeled in v1; record in description if material.

### Source Anchoring

Every event must reference a specific `source_chunk_id` and `source_span` containing the supporting text, OR be marked `confidence='inferred'` with a `user_notes` rationale. Events with neither are rejected at insert.

---

## Party Registry

### Pipeline

1. Extract candidate parties from documents (NER + LLM).
2. Cluster name variants (`Acme Corp.`, `Acme Corporation`, `Acme`).
3. User reviews via `parties review` and confirms canonical names + roles.
4. User runs `parties represent <id>` to designate the representing party. Exactly one is allowed.

### Effect of Designation

Once designated, all subsequent issue framings and the standing brief speak from that party's posture:

- "Did the *opposing party* satisfy the notice requirement?" — not "Did notice happen?"
- Adverse facts surface as **exposure** or **weakness**, not omission.
- Procedural posture options favor the representing party where law allows.

### Switching the Representing Party

Allowed but flagged: open issues are marked `stale = 1`, and existing standing briefs are linked via `superseded_by` once a fresh brief is generated under the new posture.

---

## Issue Spotting

### Pipeline

1. **Event-by-event pass.** For each confirmed event, an LLM call asks: "What legal issues might this event trigger or affect, given (jurisdiction, parties, prior events)?" Output: candidate issues with `title`, `framing`, `legal_area`, jurisdiction guess, rough priority.
2. **Cross-event consolidation.** Issues spanning multiple events (e.g., "Was the non-compete enforceable throughout the employment period?") merge; cross-references recorded in `related_event_ids`.
3. **User review (`issues review`).** User edits framings, adds missed issues, deprioritizes, or marks `na`.
4. **Prioritization.** Drivers: SOL/deadline proximity, monetary exposure, dispositive nature, novelty. The `priority` integer determines research order and brief ordering.

### Posture Framing

The `framing` and `posture` fields are written from the representing party's perspective, e.g.:

> Issue: Whether the opposing party's late notice on 2024-10-12 forfeits its right to invoke the contractual cure period under §7.3, given Delaware governing law.

This framing is what the per-issue research agent receives as the question to answer.

---

## Per-Issue Research

For each issue (highest priority first), the research agent runs the loop:

```
1. RECEIVE issue (framing, jurisdiction, posture, related events, related facts)
2. ASSESS sufficiency of existing matter authority corpus
   → If sparse: dispatch connector queries (CourtListener, GovInfo, BOE, EUR-Lex)
3. RETRIEVE via hybrid search (BM25 + vector + RRF) over matter + corpus
4. EXTRACT relevant holdings, rules, reasoning from top-k chunks
5. SYNTHESIZE issue memo with structured output (forced chunk-ID citations)
6. VERIFY all citations (eyecite → CourtListener → NLI entailment)
7. WRITE memo, link memos.id → issues.research_memo_id
8. UPDATE issue.status = 'researched' or 'unresolvable'
```

If support is insufficient, the issue is marked `unresolvable` with a clarification logged describing what's missing.

(Hybrid retrieval, embedding model, source connectors, citation verification, and PII handling are detailed in their own sections below.)

---

## Standing Brief

Single document the representing party reads to answer "where do I stand today?"

### Inputs

- Locked timeline
- Designated representing party
- Researched issues (with memos) and unresolvable issues
- Open clarifications
- Free-form facts (governing law, forum clauses, etc.)

### Sections

1. **Posture summary** — one paragraph: who the representing party is, what the matter is, where it sits today.
2. **Timeline at a glance** — confirmed events, condensed, in date order.
3. **Issues, ranked** — for each researched issue: legal question, current best read, citations, confidence. Unresolvable issues listed with what's missing to resolve them.
4. **Exposure and leverage** — adverse facts, favorable facts, and likely opposing arguments, all sourced.
5. **Deadlines and clocks** — SOL anchors and other dated obligations the timeline implies. Each tied to a specific event.
6. **Open questions ranked by impact** — pulls from clarifications and unresolvable issues, ordered by what would most change the analysis.
7. **Disclaimer** — research memo, not advice.

Every claim cites either a timeline event (with source span) or a verified authority. The brief generator rejects its own output if any claim lacks a citation.

### Regeneration

Standing briefs are snapshots. When timeline, parties, or issues change materially, prior briefs are kept in history and a new one is generated. The `superseded_by` field links the chain.

---

## Follow-up `ask` Mode

Once a matter has a locked timeline, designated representing party, and researched issues, the user can ask targeted questions via `ask`. The agent grounds answers in the populated matter state plus fresh retrieval as needed; memos produced in `ask` mode are stored with `issue_id = NULL`.

`ask` is intentionally a follow-up tool, not the primary entry point. The intake pipeline must be completed (or explicitly skipped per-step) before `ask` is enabled — this prevents the agent from answering substantive questions over an unstructured matter.

---

## Chunking Strategy

### Rules

1. **512-token target size**, measured by the embedding model's tokenizer.
2. **Section-aware boundaries.** Parse document structure first (headings, articles, holdings, dicta, footnotes). Never split mid-section if the section is under 512 tokens.
3. **Footnotes stay with parent.** A footnote is appended to the chunk containing its reference even if this pushes slightly over 512 tokens.
4. **One chunk = one citable location.** Every chunk maps to exactly one section path and byte range in the source document.
5. **10–15% overlap** between consecutive chunks within the same section.
6. **Summary-Augmented Chunking (SAC).** Prepend a 1–2 sentence document-level summary to each chunk before embedding.
7. **Structural metadata per chunk.** Store `section_path`, `start_offset`, `end_offset`, `chunk_index`. This enables precise citation back to source — and is critical for event-source anchoring.

### Parser Priority

| Format | Parser | Notes |
|--------|--------|-------|
| PDF (born-digital) | PyMuPDF + pymupdf4llm locally; **native Anthropic PDF input** for Claude analysis pass | pymupdf4llm emits clean Markdown with char-level bbox anchoring (citation-ready). Native PDF input feeds page images + extracted text to Claude in one call (32 MB / 600-page limit on 1M-context models, 100 pages on 200K). |
| PDF (scanned / photographed) | Marker (or Docling) | Best open-source quality for messy scans (layout + OCR + tables + footnotes). MIT/Apache 2.0; CPU-runnable on M-series. |
| HTML | BeautifulSoup + readability-lxml | CourtListener opinions, BOE legislation |
| Plain text | Regex-based section detection | Pasted narratives, free-form notes |
| Email threads | stdlib `email` + `talon` | `talon` strips quoted replies and signatures; threading via `In-Reply-To` / `References` headers in our own code |
| Word (.docx) | Docling | Unified Markdown schema with the PDF path |
| Images (PNG, JPG) | Claude vision (anthropic SDK image input via `file_id`) | WhatsApp screenshots, phone photos. Extracted text becomes chunk content; original preserved at `raw/uploads/`. **Surya OCR** as local fallback (Tesseract is materially weaker on photos). |

### Image-Derived Chunks

Images (`source_type = 'image_upload'`) are first-class user evidence. For the personal-matter use case (WhatsApp screenshots of conversations, phone photos of paper contracts), vision-based extraction is the default: the anthropic SDK accepts images directly, and Claude returns a structured-text rendering that is then run through the same section-aware chunking and FTS5/sqlite-vec indexing as plain text. The original image stays at `raw/uploads/` for human review and re-extraction; chunk metadata records the original image filename. Source spans for events extracted from image-derived chunks are byte offsets into the extracted text — bounding-box-precise highlighting on the original image is a v2 concern.

For chat screenshots specifically, the vision prompt asks for a normalized transcript: `[YYYY-MM-DD HH:MM] Sender: message`. This makes timestamp-bearing events directly extractable downstream. For document photos (contracts, letters), the prompt asks for layout-preserving text with section markers maintained.

A **Surya OCR** fallback is available for `--local` mode and as a cost lever if image volume grows. Surya (MIT, ~90 languages, layout + reading order + OCR, CPU-runnable) is materially better than Tesseract on phone photos and chat screenshots. Vision extraction via Claude still leads on accuracy, so it remains the default.

---

## Embedding Model

**Primary: voyage-3-large** (replaces voyage-law-2, which Voyage has been sunsetting in favor of the v3 line)

- 1024- or 2048-dim with Matryoshka, 32K token context, multilingual
- Beats voyage-law-2 on Voyage's own legal benchmarks (LeCaRDv2, MAUD) and is dramatically better on Spanish — relevant for our BOE / ECLI corpus
- ⚠ Verify current pricing and the deprecation status of voyage-law-2 against Voyage's docs before locking the choice in

**Fallback: BGE-M3** for `--local` mode

- Best all-rounder open-source embedder (dense + sparse + ColBERT-style multivec from a single model, 8K context, strong multilingual including Spanish)
- ~2 GB; runs on CPU; keeps all data on-device
- Multilingual-e5-large, gte-multilingual, jina-v3 are credible alternatives but offer no meaningful win over BGE-M3 for our use case

Retrieval sets the ceiling for the entire system: Legal RAG Bench shows legal-aware retrieval at ~90% accuracy vs ~56% for general-purpose models, so the embedding choice matters more than most downstream model picks.

---

## Retrieval Pipeline

### Hybrid Search with RRF

```
Query
  │
  ├─► BM25 via FTS5
  │     Strength: exact citations, party names, statute sections, terms of art
  │
  ├─► Dense vector via sqlite-vec (cosine)
  │     Strength: conceptual similarity ("wrongful termination" ↔ "unfair dismissal")
  │
  └─► Reciprocal Rank Fusion (k=60)
        score = w_fts / (k + fts_rank) + w_vec / (k + vec_rank)
        │
        ▼
      Top-N candidates → cross-encoder reranking (optional) → final top-k
```

### Metadata Filtering

- `jurisdiction` (partition key — always filter first)
- `doc_class` (user_fact vs authority)
- `source_type` (courtlistener, govinfo, fed_register, congress, edgar, regulations_gov, delcode, boe, eurlex, spain_regional, etc.) and `source_subtype` for regional/sub-collection tags
- `decided_date` range
- `court` level

### Context Window Management

- **Single long document (50–200 pages):** hierarchical chunking + SAC handles this at retrieval time. Final synthesis uses Claude's large context window.
- **Cross-document synthesis:** map-reduce. Extract holdings/reasoning per document in parallel, then reduce into combined analysis with conflict identification.
- **Iterative refinement:** if initial retrieval is insufficient, the agent refines the query and retrieves more before generating.

---

## Anthropic API Integration

Adopting these features is architectural — they shape how every LLM-touching subsystem is built.

### Adopt from day one

- **Files API + 1-hour prompt caching.** Upload the matter corpus (parsed docs, retrieved authorities) once at intake; reference by `file_id` for every subsequent call (event extraction, party extraction, issue spotting, research synthesis, brief). Cache document blocks with `cache_control: {"type": "ephemeral", "ttl": "1h"}`. Cache reads at 0.1× of base input cost. Combined with the Batch API, corpus tokens come out to roughly 5% of nominal cost — the single biggest cost lever in the pipeline. Verify cache hits via `usage.cache_read_input_tokens` in tests.
- **Native PDF input.** Feed PDFs directly to Claude via `{type: "document", source: {type: "file", file_id}}`. Internally Anthropic renders each page to an image *and* extracts text, then passes both to vision-capable models — beats local parsing for tables/forms/signatures and gives pixel-accurate page citations for free. Limits: 32 MB / 600 pages on 1M-context models, 100 pages on 200K. For PDFs over the limit, fall back to PyMuPDF + pymupdf4llm chunked by section.
- **Citations feature** (see Citation Verification Pipeline). First line of source-anchoring defense; not optional for our use case.
- **`client.messages.parse()` + Pydantic** for all extraction tools. Use `strict: true` on tool schemas. Catch `pydantic.ValidationError`, send the validator message back as a user message ("Your previous response failed validation: {error}. Retry."), retry up to 2× then escalate to a more capable model. No `instructor` library needed — the SDK's first-party `parse()` covers the same ground.
- **Adaptive thinking** (`thinking: {"type": "adaptive"}`) with `effort: "high"` for Sonnet extraction passes and `effort: "xhigh"` for Opus brief synthesis. No `budget_tokens` to tune. Free intelligence boost.
- **Vision input via `file_id`** (not inline base64) for chat screenshots and document photos. Distinct prompts per modality: chat screenshot → "transcribe preserving speaker turns, timestamps, message boundaries"; document photo → "OCR preserving layout, headings, footnotes, signature blocks."

### Adopt at later milestones

- **Batch API** for bulk event extraction across hundreds of chunks (M3) and NLI verification at scale (M9). 50% discount on all tokens, ≤24 hr SLA, supports tools/vision/citations/caching. Pair with prompt caching: shared system + document prefix caches once, reads cheaply across the whole batch.
- **Compaction** (`compact-2026-01-12` beta) for `ask` mode once a matter has a populated standing brief. Triggers around 150K tokens by default. Critical: append full `response.content` blocks to messages (not just text) — compaction blocks must round-trip.
- **Task budgets** (`task-budgets-2026-03-13` beta) for the issue-research agentic loop. Tells the model how many tokens it has across the whole loop so it self-moderates.
- **Anthropic SDK `tool_runner`** helper for the per-issue research agentic loop (M7). Manual loops elsewhere where step-by-step observability matters more than convenience.

### Skip entirely

- **Managed Agents.** Our pipeline is code-orchestrated and stepwise (timeline → parties → issues → brief), not open-ended exploration. SQLite is our source of truth; we control the loop.
- **Memory tool** (`memory_20250818`). We have SQLite with a structured schema — that's our memory. Don't bolt on Claude's filesystem-based memory.
- **Computer use.**
- **MCP servers.** None of the target sources (CourtListener, GovInfo, Federal Register, Congress.gov, SEC EDGAR, Regulations.gov, Delaware Code, BOE, Spanish regional gazettes, EUR-Lex) have first-party MCP servers, and rolling our own is more work than calling REST from a tool function.
- **Web search / web fetch tools.** Defer; revisit only if corpus retrieval keeps missing in M9. The verified-citation pipeline gives stronger grounding than web search in any case.
- The deprecated `output_format` parameter and `budget_tokens`. Use `output_config.format` and adaptive thinking instead.

### Critical architectural constraint

The **Citations feature is incompatible with `output_config.format`** (structured outputs) — the API returns 400. Any call that needs *both* citation grounding *and* a strict typed schema must use Citations + a strict-schema tool with `tool_choice: {"type": "tool", "name": "..."}` instead of `output_config.format`. This shapes every extraction-with-citations contract. Encode the rule in the tool-contract layer from the start.

### Default model assignment

- **Claude Opus 4.7** — standing brief synthesis (`effort: xhigh`); per-issue research synthesis where final output quality matters most
- **Claude Sonnet 4.6** — event extraction, party extraction, issue spotting (`effort: high`); the workhorse for structured extraction across the matter
- **Claude Haiku 4.5** — local NLI fallback if Bespoke-MiniCheck unavailable; high-volume citation triage; cheap classifications

---

## Source Connectors

### CourtListener (US Federal + State)

- **API:** `https://www.courtlistener.com/api/rest/v4/`
- **Auth:** HTTP Token (free)
- **Rate limit:** 5,000 requests/hour
- **Key endpoints:** `/search/`, `/opinions/`, `/clusters/`, `/citation-lookup/` (validates citations against 18M+ database — critical for hallucination prevention; status codes 200/404/400/300), `/citations/`
- **Coverage:** 3,358 jurisdictions, 18M+ citations, ~500M PACER/RECAP objects
- **Python SDK:** `pip install courtlistener-api-client`
- **Existing MCP server:** `courtlistener-mcp` (caching + rate limiting)

### GovInfo (US Federal Statutes, Regulations, Federal Register)

- **API:** `https://api.govinfo.gov/`
- **Auth:** API key from api.data.gov (free)
- **Rate limit:** 36,000 requests/hour
- **Key collections:** USCODE, CFR, FR, BILLS, PLAW, USCOURTS
- **Endpoints:** `POST /search`, `GET /packages/{id}/summary`, `GET /packages/{id}/granules`
- **Formats:** txt, xml, pdf, MODS metadata
- **Role:** primary authority retrieval. GovInfo is the canonical source for the U.S. Code, CFR, and the Federal Register; Congress.gov / Federal Register / EDGAR sit alongside as specialized overlays.

### Federal Register (Live Rulemaking Overlay)

- **API:** `https://www.federalregister.gov/api/v1/`
- **Auth:** none, no key required
- **Why both this and GovInfo's FR collection:** federalregister.gov has richer filtering (agency, doc type, comment-period status, executive order metadata) and same-day publication. GovInfo is the long-term canonical archive. v1 fetches "live" rulemaking via federalregister.gov and falls back to GovInfo FR packages for citation grounding.
- **Endpoints:** `/documents`, `/documents/{document_number}`, `/agencies`, `/public-inspection-documents`, `/suggested_searches`
- **Formats:** JSON, CSV; full-text via `body_html_url` / `raw_text_url`

### Congress.gov (Live Legislative Tracking)

- **API:** `https://api.congress.gov/v3/`
- **Auth:** API key from api.data.gov (free)
- **Rate limit:** 5,000 requests/hour
- **Endpoints:** `/bill`, `/amendment`, `/committee-report`, `/communication`, `/nomination`, `/treaty`, `/member`, `/congress`, `/summaries`
- **Formats:** JSON or XML; default 20 results per page, max 250
- **Role:** distinct from GovInfo. GovInfo holds enacted public laws (PLAW) and bill text packages; Congress.gov tracks live bill status, sponsors, committee actions, and member metadata. Use Congress.gov for "is this bill still pending?" and "what was the floor vote?"; use GovInfo for the codified text once enacted.

### SEC EDGAR (Securities Filings)

- **API:** `https://data.sec.gov/` (RESTful JSON)
- **Auth:** none, but **`User-Agent` header is mandatory** in the form `CompanyName contact@example.com`. Requests without it are rejected.
- **Rate limit:** 10 requests/second across all EDGAR domains (`data.sec.gov`, `efts.sec.gov`, `www.sec.gov`); exceeding triggers a 403 + ~10-minute IP block. Token-bucket the client well below this — never burst.
- **Key endpoints:** `/submissions/CIK{cik}.json` (filing history), `/api/xbrl/companyfacts/CIK{cik}.json` (extracted XBRL facts), `/api/xbrl/companyconcept/CIK{cik}/us-gaap/{tag}.json`, full-text search via `efts.sec.gov/LATEST/search-index`
- **Role:** primary documents for matters touching public-company disclosure (10-K/10-Q/8-K, proxy/DEF 14A, Schedule 13D, Form 4). Often load-bearing in Delaware corporate governance disputes.

### Regulations.gov (Rulemaking Dockets and Comments)

- **API:** `https://api.regulations.gov/v4/`
- **Auth:** API key from api.data.gov (free); `DEMO_KEY` works for exploration only
- **Rate limit:** 1,000 requests/hour per key (lower than the others — budget accordingly). Increase requests are case-by-case via GSA.
- **Endpoints:** `/dockets`, `/documents`, `/comments`, plus `/{type}/{id}` detail variants. Comments have an attachments sub-resource for supporting filings.
- **Role:** comments on proposed rules and the supporting record behind final rules. Useful for matters touching agency rulemaking history (administrative-law arguments, *Chevron*/post-*Loper Bright* deference questions, public-comment review).

### Delaware Code and Delaware Authority

Delaware case law is well-covered by CourtListener — Court of Chancery (`del-ch`), Delaware Supreme Court (`del`), and Superior Court are all indexed. The gaps are statutory and registry data:

- **Delaware Code (`delcode.delaware.gov`):** **no public API, no bulk download.** Only authenticated PDFs and HTML pages. v1: HTML/PDF fetch on demand into the matter authority store, anchored by Title/Chapter/Section (e.g., 8 Del. C. § 102). Delaware General Corporation Law (Title 8) and the LLC Act (Title 6) are the highest-priority subsets.
- **Delaware Administrative Code (`regulations.delaware.gov/AdminCode`):** same pattern — HTML/PDF only, no API.
- **Division of Corporations entity search (`icis.corp.delaware.gov`):** **no public API; CAPTCHA-gated portal.** v1: do not automate. If entity status / file number is needed, the user pastes it manually; we extract and store. Revisit if a commercial alternative is approved.
- **Court of Chancery / Delaware Supreme Court opinions:** use CourtListener (already covered above). No separate connector needed.

### BOE (Spain — Legislation)

- **API:** `https://www.boe.es/datosabiertos/api/`
- **Auth:** None
- **Endpoints:** `/legislacion-consolidada` (search), `/legislacion-consolidada/id/{id}/texto` (full), `/legislacion-consolidada/id/{id}/texto/bloque/{id_bloque}` (block-level), `/legislacion-consolidada/id/{id}/metadatos` (ELI metadata)
- **Formats:** XML default, JSON for search/metadata
- **Parsing:** Canary parses BOE XML into hierarchical AST

### EUR-Lex (EU Overlay)

- **API:** CELLAR SPARQL endpoint
- **Constraints:** 60s query timeout, <5 concurrent connections per IP
- **Python:** `pip install eurlex`

### Spain — Autonomous-Region Gazettes (BOPV, DOGC, BOJA, others)

National BOE covers state-level legislation. Autonomous communities legislate independently in their own areas of competence (employment, consumer protection, residential leases, regional commercial code variations) and publish in their own gazettes. For matters with a regional element, a single regional connector — parameterized by `source_subtype` — covers each gazette. API maturity varies widely; two integration tiers:

**Tier 1 — first-class APIs:**

- **BOPV (País Vasco):** REST API on Open Data Euskadi (`opendata.euskadi.eus/api-bopv/`) covering BOPV publications from 2008 onward, with ELI metadata. Auth and rate-limit details to confirm at integration time; documented under the broader Open Data Euskadi APIs.
- **DOGC (Catalunya):** no first-class REST API, but documents are published in **Akoma Ntoso XML, RDF, Turtle, and ELI** alongside HTML/PDF. Datasets are downloadable from Dades Obertes Catalunya and the Portal Jurídic de Catalunya. Fetch by ELI URI deref + dataset pull.

**Tier 2 — search portals only (HTML/PDF + ELI deref):**

- **BOJA (Andalucía):** advanced-search portal (`juntadeandalucia.es/eboja`) and RSS feed; no documented API.
- **DOGV (Valencia), BOCM (Madrid), DOG (Galicia), BOA (Aragón), BORM (Murcia), BON (Navarra):** search portals and HTML/PDF downloads. Most expose ELI URIs for stable identification even without a first-class API.

**Unifying overlay — datos.gob.es SPARQL:** the Spanish government's open-data portal aggregates ELI-tagged legislation from BOE and the autonomous communities and exposes a SPARQL endpoint (`datos.gob.es/en/accessible-sparql`). Use this as a discovery layer — analogous to EUR-Lex CELLAR for EU law — then fetch the full text from the regional gazette. ELI specifications were extended to autonomous communities in February 2022; coverage applies to legislation published on or after 1978-12-29.

**v1 implementation:** one connector module with per-region adapters keyed off `source_subtype`. BOPV gets the REST path; DOGC gets the ELI/Akoma Ntoso path; the rest fall back to HTML/PDF scrape with ELI URI as canonical identifier. `parse-ecli` already handles the citation-extraction half.

### Spain Case Law (CENDOJ) — v1 Workaround

CENDOJ reuse terms are unclear for automation. **v1:** support manual upload of case PDFs the user obtains. Extract metadata (court, date, parties, ECLI) on ingest using `parse_ecli`. Revisit automation after legal review.

### Controlled Web Search

Agent proposes queries; user approves; results ingested only from a configurable allowlist. Each fetch stored with URL, fetch date, domain.

### Connector Configuration (Environment Variables)

All connector credentials and headers are read from environment variables, mirroring the existing pattern (`ANTHROPIC_API_KEY`, `VOYAGE_API_KEY`). One env var per source; missing values cause the connector to fail loudly with a message naming the variable. No keys are committed to the repo.

| Variable | Purpose | Required? | Format |
|---|---|---|---|
| `COURTLISTENER_API_TOKEN` | CourtListener auth | yes for any CourtListener call | opaque token |
| `GOVINFO_API_KEY` | GovInfo (api.data.gov) | yes | api.data.gov key |
| `CONGRESS_API_KEY` | Congress.gov (api.data.gov) | yes | api.data.gov key |
| `REGULATIONS_API_KEY` | Regulations.gov (api.data.gov) | yes | api.data.gov key |
| `EDGAR_USER_AGENT` | SEC EDGAR `User-Agent` header — **mandatory by SEC**; requests without it are rejected | yes for any EDGAR call | `"legal-agent/0.1 <user-email>"` (e.g. `"legal-agent/0.1 adam@samachi.com"`) |
| `LEGAL_AGENT_USER_EMAIL` | Generic contact email used as a fallback for `EDGAR_USER_AGENT` and any future source that needs a courtesy contact | optional | RFC-5322 email |

Federal Register, BOE, EUR-Lex, BOPV, DOGC, BOJA, and the rest of the Spanish regional gazettes do not require credentials at this time. If any of them later add auth, add a new variable using the same prefix-by-source pattern.

### Caching and Resilience

- **Cache:** diskcache (SQLite-backed). Case law: 30-day TTL. Legislation: 7-day. EDGAR filings: 30-day. Federal Register / Congress.gov / Regulations.gov: 24h. Search results: 10-min.
- **Retry:** tenacity, exponential backoff (min 2s, max 60s, 5 attempts).
- **Pagination:** cursor-based for CourtListener; `offsetMark` for GovInfo; `offset/limit` for BOE; page-number for Congress.gov (default 20, max 250); `page[number]`/`page[size]` for Regulations.gov; date-window iteration for EDGAR.
- **Per-source rate budgets enforced client-side** (token-bucket per host): CourtListener 5,000/hr, GovInfo 36,000/hr, Congress.gov 5,000/hr, Regulations.gov 1,000/hr, EDGAR 10/sec **hard** (budget at ~5/sec to leave headroom for retries — bursts trigger 10-min IP block). EDGAR also requires a `User-Agent: legal-agent <user-email>` header on every request.

---

## Citation Verification Pipeline

Every citation in agent output is verified before being shown. Multiple layers of defense, ordered cheapest-first.

```
LLM generates response (Anthropic Messages API)
  │
  ├─► Layer 0: Anthropic Citations feature
  │     Set citations: {enabled: true} on document blocks. Response interleaves
  │     text with cited_text spans + document_index + char/page/block locations.
  │     cited_text does NOT count toward output tokens.
  │     Strongest first line of defense — pre-verified spans into the matter
  │     corpus, returned as part of the generation contract.
  │     ⚠ Mutually exclusive with output_config.format. Calls needing both:
  │       use citations + strict-schema tool with tool_choice instead.
  │
  ├─► Layer 1: Extract external citations via eyecite
  │     Recognizes US case cites, short form, supra, id., statutory cites
  │     Resolves short/supra/id to antecedents
  │
  ├─► Layer 2: Verify against CourtListener Citation Lookup API
  │     POST text → normalized citations + status codes (404/400/300)
  │
  ├─► Layer 3: Verify chunk-ID references exist in retrieval results
  │     Structured output forces the LLM to cite specific chunk IDs.
  │     Reject any chunk ID not in the retrieval set.
  │
  ├─► Layer 4: Local NLI / faithfulness check (Bespoke-MiniCheck-7B)
  │     For each (claim, cited passage): does the passage entail the claim?
  │     Bespoke-MiniCheck-7B (~4 GB quantized, CPU-okay) outperforms
  │     prompt-based "does X support Y" by a wide margin in 2025-2026
  │     benchmarks and is much cheaper than another LLM call.
  │     MiniCheck-Flan-T5-Large for very low-resource environments.
  │
  └─► Final output
        ✓ Verified citations presented normally
        ⚠ Unverified citations flagged with reason
        ✗ Failed citations removed, noted as "insufficient support"
```

### Spanish/EU Citation Handling

- `parse_ecli` for ECLI identifiers
- BOE legislation cited by ELI where available
- Manual verification against BOE API for Spanish statutes

---

## Clarification Ledger

The agent maintains a structured ledger of open questions to the user. Clarifications are surfaced in three places:

1. **During timeline review** — date conflicts, missing actors, ambiguous descriptions.
2. **During issue spotting** — when an event implicates an issue but key facts (governing law, jurisdiction, contract terms) are missing.
3. **During research** — when retrieval reveals a fork in legal theory and the agent cannot resolve without more facts.

### Standard Required Fields

| Field | When Needed |
|-------|-------------|
| Jurisdiction(s) | Always |
| Governing law clause | If contract/agreement involved |
| Procedural posture | If litigation or imminent litigation |
| Specific question | Per issue and per `ask` |
| Forum / arbitration | If dispute resolution implicated |

If 2+ required fields are missing or ambiguous on a given issue, the agent asks up to 3 clarifying questions before proceeding. Answers are stored in `clarifications` and pre-fill subsequent issues in the same matter.

---

## Privacy and PII Handling

### Cloud LLM Calls

- **Default:** Presidio-based PII detection runs on text before it is sent to a cloud LLM.
- **Redaction mode (`--redact`):** Replace detected entities with consistent placeholders (`PARTY_A`, `DATE_1`, `AMOUNT_1`). Session-only mapping table (never persisted). Deanonymize the LLM response before display.
- **Local mode (`--local`):** Route all LLM calls through Ollama. No data leaves the machine. Lower quality but maximum privacy.

### What Presidio Catches

Standard PII (names, addresses, SSNs) plus custom recognizers for:

- Case/docket numbers
- Client matter IDs
- Bar numbers
- Court-specific identifiers

### Data at Rest

- All matter data under `~/.legal-agent/matters/` with filesystem permissions.
- No telemetry, no cloud sync, no analytics.
- Export is explicit and user-initiated.

---

## Agent Tools

The agents use Claude's native tool-calling. v1 has no orchestration framework; if complexity grows, migrate to LangGraph.

### Intake & Timeline Tools

| Tool | Purpose |
|------|---------|
| `extract_events_from_chunk` | LLM extracts dated event candidates from a chunk |
| `add_event` | Insert an event with mandatory source anchoring |
| `merge_events` | Merge duplicate event candidates from multiple sources |
| `confirm_event` | Mark an event `confirmed_by_user = 1` |
| `lock_timeline` | Sets `matter.timeline_locked_at` |
| `list_timeline` | Returns events in date order with sources |

### Party Tools

| Tool | Purpose |
|------|---------|
| `extract_parties` | NER + LLM produce candidate parties from documents |
| `cluster_aliases` | Merge name variants |
| `register_party` | Insert a confirmed party |
| `set_representing_party` | Designate the representing party (idempotent; flips others to 0) |
| `list_parties` | Return parties with roles and representing flag |

### Issue Tools

| Tool | Purpose |
|------|---------|
| `spot_issues_for_event` | Per-event LLM call, returns candidate issues |
| `consolidate_issues` | Merge cross-event issues |
| `register_issue` | Insert a confirmed issue |
| `update_issue_priority` | Reorder by representing-party impact |
| `mark_issue_stale` | Triggered automatically by timeline/party changes |

### Research Tools

| Tool | Purpose |
|------|---------|
| `search_matter` | Hybrid retrieval over the current matter's documents |
| `search_courtlistener` | Query CourtListener (US case law, RECAP/PACER docs, citation lookup) |
| `search_govinfo` | Query GovInfo (USCODE, CFR, FR, BILLS, PLAW, USCOURTS) |
| `search_fed_register` | Query Federal Register live rulemaking |
| `search_congress` | Query Congress.gov (bills, amendments, members, committee actions) |
| `search_edgar` | Query SEC EDGAR submissions and XBRL company facts |
| `search_regulations_gov` | Query Regulations.gov dockets, documents, and comments |
| `fetch_delcode` | Fetch a Delaware Code section by Title/Chapter/Section (HTML/PDF scrape) |
| `search_boe` | Query BOE (Spain national legislation) |
| `search_spain_regional` | Query a Spanish autonomous-region gazette by `source_subtype` (BOPV/DOGC/BOJA/DOGV/BOCM/DOG/BOA/BON/BORM); routes via per-region adapter |
| `search_eurlex` | Query EUR-Lex SPARQL |
| `search_datos_gob_sparql` | Discover Spanish ELI-tagged legislation across BOE + autonomous communities |
| `search_web` | Propose web search (user-approved) |
| `verify_citation` | Check citation against CourtListener |
| `read_document` | Read a specific chunk or document by ID |

### Brief & Ask Tools

| Tool | Purpose |
|------|---------|
| `generate_standing_brief` | Synthesize timeline + issues + research into a posture-framed brief |
| `ask_clarification` | Request missing information from user |
| `list_facts` | Retrieve free-form facts |
| `list_open_questions` | Check the clarification ledger |

---

## Dependency Stack

### Core

| Package | Purpose |
|---------|---------|
| typer | CLI framework |
| rich | Terminal formatting |
| sqlite3 (stdlib) | Database |
| sqlite-vec | Vector search |
| pydantic | Tool-call schemas + validation |
| voyageai | Embedding API (voyage-3-large) |
| anthropic | LLM API (Claude); Files API, Citations, prompt caching, vision, batch |
| eyecite | US legal citation extraction and resolution |
| PyMuPDF + pymupdf4llm | Born-digital PDF parsing → byte-anchored Markdown |
| marker-pdf | Scanned / photographed PDFs (layout + OCR + tables) |
| docling | .docx and (alternative) PDF parsing → unified Markdown schema |
| beautifulsoup4 + readability-lxml | HTML parsing + boilerplate stripping |
| talon | Email quote/signature stripping |
| Pillow | Image handling (preprocessing, format normalization, fixture rendering) |
| httpx | Async HTTP client for connectors |
| diskcache | SQLite-backed response caching |
| tenacity | Retry with exponential backoff |
| presidio-analyzer / -anonymizer | PII detection + redaction |
| spacy + en_core_web_lg | NER (parties, dates) |
| dateparser | Free-text date parsing for event extraction |

### Optional

| Package | Purpose |
|---------|---------|
| parse-ecli | ECLI identifier parsing (Spanish/EU) |
| eurlex | EUR-Lex SPARQL client |
| sec-edgar-api | SEC EDGAR submissions / XBRL wrapper (handles UA + rate budget) |
| SPARQLWrapper | datos.gob.es discovery queries (and fallback for EUR-Lex CELLAR) |
| surya-ocr | Local OCR fallback for image extraction (replaces Tesseract) |
| bespoke-minicheck (HF weights) | Local NLI / faithfulness verification of cited claims |
| sentence-transformers + BGE-M3 | Local embedding fallback for `--local` mode |
| ollama | Local LLM fallback |
| cohere | Cloud reranker (Cohere Rerank 3.5) |
| FlagEmbedding (BGE-reranker-v2-m3) | Local reranker |
| promptfoo | Prompt + retrieval regression evals |

---

## CLI Commands

```
legal-agent matter create "Non-Compete Dispute"
legal-agent matter list
legal-agent matter switch <id>
legal-agent matter export <id>

# Step 1: Intake (user evidence)
legal-agent intake upload ./contract.pdf
legal-agent intake upload ./whatsapp-thread.png   # image → vision extraction
legal-agent intake upload ./contract-photo.jpg
legal-agent intake email                      # paste email thread interactively
legal-agent intake text "Employee was terminated on Jan 15, 2025..."

# Step 2: Timeline
legal-agent timeline build                    # extract candidates from current corpus
legal-agent timeline review                   # interactive confirm/edit/merge/discard
legal-agent timeline show
legal-agent timeline lock

# Step 3: Parties
legal-agent parties review                    # confirm canonical names + roles
legal-agent parties represent <id>            # designate representing party
legal-agent parties list

# Step 4: Issues
legal-agent issues spot                       # run spotting over locked timeline
legal-agent issues review                     # confirm/edit/prioritize
legal-agent issues list

# Step 5: Authority fetches (manual or agent-driven)
legal-agent ingest fetch --source courtlistener --query "Delaware non-compete"
legal-agent ingest fetch --source boe --query "no competencia post-contractual"
legal-agent ingest fetch --source congress --query "non-compete clause act"
legal-agent ingest fetch --source edgar --cik 0000320193 --form 10-K
legal-agent ingest fetch --source delcode --citation "8 Del. C. § 102"
legal-agent ingest fetch --source spain_regional --subtype dogc --query "treball clàusula no competència"

# Step 6: Per-issue research
legal-agent issues research --all             # research every open issue in priority order
legal-agent issues research <id>              # one issue

# Step 7: Standing brief
legal-agent brief generate
legal-agent brief show
legal-agent brief export --format markdown

# Follow-up
legal-agent ask "Can the non-compete be enforced against an employee in Spain?"
legal-agent ask --redact "What are the tax implications for PARTY_A?"
legal-agent ask --local "Summarize the key contract terms"

# Auxiliaries
legal-agent search "non-compete enforceability Delaware"
legal-agent search --jurisdiction us-de --type authority "consideration requirement"
legal-agent memo list
legal-agent memo show <id>
legal-agent memo export <id> --format markdown
legal-agent facts list
legal-agent facts add --category governing_law "Contract specifies Delaware law"
legal-agent clarifications list
```

---

## Milestones

### 1. Matter Shell, Intake, and Storage

- [ ] Scaffold Python package with pyproject.toml
- [ ] Typer CLI with `matter` subcommands (create, list, switch, export)
- [ ] SQLite schema (all tables above)
- [ ] Filesystem layout (`~/.legal-agent/matters/{id}/`)
- [ ] `intake upload`, `intake email`, `intake text` commands
- [ ] Basic configuration (API keys, model preferences)

### 2. Ingestion and Retrieval Foundation

- [ ] PDF, HTML, plain text, email thread, and image parsers
- [ ] Vision-based image extraction via Claude (chat-screenshot transcript prompt; document-photo layout-preserving prompt); originals preserved
- [ ] Section-aware chunking (512-token, hierarchical, overlap)
- [ ] SAC (document-level summary prefix)
- [ ] FTS5 indexing for BM25
- [ ] sqlite-vec embedding and indexing (voyage-3-large; BGE-M3 fallback for `--local`)
- [ ] Hybrid retrieval with RRF fusion
- [ ] `search` command (working before any generative features)
- [ ] **Evaluation fixtures from day one** — retrieval precision, citation-span matching, three-way decomposition (correctness / groundedness / retrieval accuracy). Initial fixture: `tests/fixtures/matters/pereira-volnyx/` covers text/email/markdown/PNG/JPG with date conflicts, single-source events, fictitious citation, and footnote-with-parent.

### 3. Timeline Construction

- [ ] Event extractor (per-chunk LLM with structured output)
- [ ] Date normalization (dateparser + ISO 8601 + precision)
- [ ] Source-anchor enforcement (reject events with no source and no rationale)
- [ ] Cross-document deduplication and merge
- [ ] `timeline build`, `timeline review`, `timeline show`, `timeline lock`
- [ ] Append-after-lock detection → mark dependent issues stale
- [ ] Eval: timeline accuracy on labeled fixtures (event recall, date precision, source attribution)

### 4. Parties and Representing-Party Model

- [ ] Party extractor (NER + LLM)
- [ ] Alias clustering
- [ ] `parties review`, `parties represent`, `parties list`
- [ ] Posture-framing utility (rewrites questions from representing party's view)

### 5. Issue Spotting

- [ ] Per-event spotter (LLM with structured output)
- [ ] Cross-event consolidation
- [ ] `issues spot`, `issues review`, `issues list`
- [ ] Priority scoring (SOL, exposure, dispositive, novelty)
- [ ] Eval: issue recall on labeled fixtures, posture-framing correctness

### 6. Authority Connectors

- [ ] CourtListener connector (search, opinions, citation lookup; covers Delaware Chancery + Supreme via `del-ch`/`del`)
- [ ] GovInfo connector (USCODE, CFR, FR, BILLS, PLAW, USCOURTS)
- [ ] Federal Register connector (live rulemaking overlay; falls back to GovInfo FR for archive)
- [ ] Congress.gov connector (bills, amendments, members, committee actions)
- [ ] SEC EDGAR connector (submissions, XBRL company facts, full-text search; mandatory `User-Agent` + 10 req/sec ceiling)
- [ ] Regulations.gov connector (dockets, documents, comments; lower 1,000/hr budget)
- [ ] Delaware Code fetcher (HTML/PDF scrape, anchored by Title/Chapter/Section; Title 8 + Title 6 priority)
- [ ] BOE connector (legislation, block-level retrieval)
- [ ] Spanish autonomous-region gazette connector (BOPV REST + DOGC ELI/Akoma Ntoso + Tier-2 HTML/PDF scrape; per-region adapter keyed off `source_subtype`)
- [ ] datos.gob.es SPARQL discovery layer (Spanish ELI-tagged legislation across state + regions)
- [ ] EUR-Lex connector (SPARQL)
- [ ] Caching (diskcache, tiered TTLs)
- [ ] Retry (tenacity, exponential backoff) + per-host token-bucket rate limiter
- [ ] `ingest fetch` command (supports `--source` and `--subtype` for regional routing)
- [ ] Citation verification wired into CI

### 7. Per-Issue Research Agent

- [ ] Research loop (assess sufficiency → retrieve → extract → synthesize)
- [ ] Structured output via Claude tool_use (forced chunk-ID citations)
- [ ] Citation verification pipeline (eyecite → CourtListener → NLI)
- [ ] `issues research --all` and `issues research <id>`
- [ ] Memo storage linked to issues

### 8. Standing Brief

- [ ] Brief generator (timeline + issues + research → posture-framed)
- [ ] Citation rejection on missing-citation claims
- [ ] `brief generate`, `brief show`, `brief export`
- [ ] Regeneration + supersedes chain on material change

### 9. Follow-up Mode and Polish

- [ ] `ask` over populated state (matter must be in "post-brief" state)
- [ ] `--redact` (Presidio) and `--local` (Ollama) modes
- [ ] Cross-encoder reranking (optional, measured)
- [ ] Controlled web search (allowlisted domains, user approval)
- [ ] Expand evaluation: ambiguity detection, unsupported-claim refusal
- [ ] Standard disclaimer surface on every memo and brief
- [ ] Output labeling (AI-generated, citations verified/unverified)
- [ ] Documentation and usage guide

---

## Validation Criteria

- Given one matter, the user can ingest free text, uploaded documents (PDF, plain text, markdown), uploaded images (chat screenshots, phone photos of contracts), and pasted email threads via `intake`.
- `search` returns relevant results using hybrid BM25 + vector retrieval before any generative features exist.
- `timeline build` produces a draft timeline with every event source-anchored to a specific chunk + offset.
- `timeline review` lets the user confirm/edit/merge/discard, and `timeline lock` gates downstream stages.
- `parties review` and `parties represent` produce exactly one designated representing party.
- `issues spot` produces a prioritized list of issues, each tied to a triggering event and framed from the representing party's posture.
- The tool can fetch a small authoritative corpus for US federal (CourtListener, GovInfo, Federal Register, Congress.gov, SEC EDGAR, Regulations.gov), Delaware (CourtListener Chancery/Supreme + Delaware Code on-demand), and Spain (BOE plus at least one autonomous-region gazette via the regional connector).
- `issues research` produces verified-citation memos or marks issues `unresolvable` with explicit "what's missing."
- Every citation in a memo is verified (eyecite + CourtListener at minimum).
- `brief generate` produces a standing brief with no uncited claims, written from the representing party's posture.
- Switching the representing party marks dependent state stale and supersedes the prior brief.
- `ask` is gated until the matter has a locked timeline, a representing party, and at least one researched issue (or an explicit override).
- `--redact` strips PII before cloud LLM calls and restores it in the response.
- `--local` completes a query without any network calls to LLM providers.

---

## Risks to Manage Early

| Risk | Mitigation |
|------|-----------|
| Bad event extraction propagates to bad issues and bad brief | Mandatory user review/confirm/lock; source-anchor required; date conflicts surfaced not auto-resolved |
| Posture-framing introduces bias / omits adverse facts | Brief generator must include an "exposure and leverage" section listing adverse facts; refuse to omit known weaknesses |
| Timeline drift after additional evidence is added | Append-after-lock marks dependent issues `stale = 1`; brief regeneration required before `ask` proceeds |
| Spain case law (CENDOJ) automation may violate reuse terms | v1: manual upload only; revisit after legal review |
| Uneven free coverage for non-Delaware US state law | Document coverage gaps; allow user to manually supplement |
| Agent sounds confident without sufficient support | Strict evidence policy: refuse unsupported conclusions, flag assumptions, require verified citations |
| Embedding model quality caps retrieval ceiling | Use voyage-3-large (verify current pricing / deprecation status of voyage-law-2 against Voyage's docs); BGE-M3 as local fallback; evaluate against general-purpose models on your corpus |
| Anthropic Citations + structured outputs are mutually exclusive | Calls needing both must use Citations + strict-schema tool (`tool_choice`) instead of `output_config.format`. Encode this in the tool-contract layer from day one. |
| Context window limits for multi-document synthesis | Map-reduce pattern; iterative refinement |
| PII leakage in cloud LLM calls | Presidio redaction by default; `--local` for maximum sensitivity |
| Rate limiting on free-tier APIs | diskcache; tenacity retry; respect rate headers |

---

## Key References

- [OLAW (Harvard LIL)](https://github.com/harvard-lil/olaw) — tool-based legal RAG reference architecture
- [eyecite](https://github.com/freelawproject/eyecite) — legal citation extraction (55M+ formats)
- [courtlistener-mcp](https://github.com/blakeox/courtlistener-mcp) — MCP server for CourtListener
- [Legal RAG Bench](https://arxiv.org/abs/2408.10343) — retrieval evaluation benchmark
- [L-MARS](https://arxiv.org/abs/2509.00761) — multi-agent legal research (96% accuracy)
- [Stanford Legal RAG Hallucinations Study](https://dho.stanford.edu/wp-content/uploads/Legal_RAG_Hallucinations.pdf) — 17–33% hallucination in commercial tools
- [sqlite-vec hybrid search patterns](https://alexgarcia.xyz/blog/) — RRF fusion SQL
- [Canary](https://github.com/hadronomy/canary) — BOE XML parser
- [Microsoft Presidio](https://github.com/microsoft/presidio) — PII detection and redaction
