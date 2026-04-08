# Personal Legal Agent — MVP Plan

## Goal

Create a private, CLI-first research agent for one active legal matter at a time. The system accepts manually provided situation context, builds a matter-scoped knowledge base, independently gathers approved legal authorities, and produces citation-backed research notes that explicitly flag uncertainty and refuse to present themselves as legal counsel.

## Principles

- **Research memo, not advice.** Every substantive claim must cite matter evidence or a retrieved authority. If support is insufficient, the agent says so and suggests what to search next.
- **User facts, authorities, and AI outputs are never mixed.** Model-generated summaries are stored in a separate class and never treated as source truth.
- **Citation grounding is verified, not assumed.** Every citation in an output is machine-checked against source databases before being presented to the user.
- **Ambiguity is surfaced, not papered over.** When jurisdiction, timeline, governing law, or procedural posture is materially missing, the agent asks — it does not guess.

---

## Architecture

```
User (CLI)
  │
  ├─► MatterManager
  │     ├─► FactProfile         (structured facts, issues, jurisdictions, open questions)
  │     ├─► DocumentStore        (raw files on disk, metadata + chunks in SQLite)
  │     └─► AuthorityFetcher     (CourtListener, GovInfo, BOE, EUR-Lex, allowlisted web)
  │           │
  │           ▼
  │     IngestionPipeline
  │       ├─ Parse structure (PDF, HTML, plain text, email threads)
  │       ├─ Section-aware chunking (512-token, hierarchical, SAC-prefixed)
  │       ├─ Metadata extraction (jurisdiction, date, court, parties, section path)
  │       ├─ FTS5 indexing (lexical / BM25)
  │       └─ Embedding + sqlite-vec indexing (semantic)
  │
  ├─► HybridRetrieval
  │     ├─ BM25 via FTS5
  │     ├─ Dense vector via sqlite-vec
  │     ├─ Reciprocal Rank Fusion (k=60)
  │     └─ Cross-encoder reranking (top-k before generation)
  │
  ├─► ResearchAgent
  │     ├─ Query decomposition (break legal question into sub-problems)
  │     ├─ Iterative retrieval loop (retrieve → assess sufficiency → refine or proceed)
  │     ├─ ClarificationLedger (structured research brief, missing-field detection)
  │     ├─ CitationVerifier (eyecite extraction → CourtListener lookup → NLI entailment check)
  │     └─ PIIRedactor (Presidio-based, placeholder mapping for cloud LLM calls)
  │
  └─► ResearchMemo
        ├─ Claims with inline citation IDs (verified)
        ├─ Unresolved assumptions flagged
        ├─ Unsupported conclusions refused
        └─ Standard disclaimer
```

---

## Storage Architecture

### Design Decisions

- **sqlite-vec + FTS5 in a single `.db` file per matter.** Single-file portability, zero infrastructure, built-in BM25, and published hybrid search patterns with RRF fusion. ChromaDB is ruled out (no built-in BM25). LanceDB is an alternative only if the corpus exceeds what sqlite-vec handles comfortably.
- **Raw files on filesystem, metadata + chunks + embeddings in SQLite.** Large PDFs stay on disk; the DB stores everything needed for search and citation resolution.
- **Citation graph as a first-class data structure.** Forward and backward citation links stored alongside chunks, enabling authority scoring and graph traversal.

### SQLite Schema (per matter)

```sql
-- Matter metadata
CREATE TABLE matter (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    jurisdictions TEXT,          -- JSON array: ["us-federal", "us-de", "es"]
    status      TEXT DEFAULT 'active',
    created_at  TEXT DEFAULT (datetime('now')),
    updated_at  TEXT DEFAULT (datetime('now'))
);

-- Fact profile: structured facts, issues, open questions
CREATE TABLE facts (
    id          INTEGER PRIMARY KEY,
    matter_id   TEXT REFERENCES matter(id),
    category    TEXT NOT NULL,   -- 'fact' | 'issue' | 'open_question' | 'jurisdiction' | 'timeline'
    content     TEXT NOT NULL,
    source      TEXT,            -- which document or user input provided this
    created_at  TEXT DEFAULT (datetime('now'))
);

-- Raw documents (metadata; actual files on disk)
CREATE TABLE documents (
    id              TEXT PRIMARY KEY,
    matter_id       TEXT REFERENCES matter(id),
    doc_class       TEXT NOT NULL,   -- 'user_fact' | 'authority' | 'ai_output'
    source_type     TEXT NOT NULL,   -- 'upload' | 'email_paste' | 'courtlistener' | 'govinfo' | 'boe' | 'eurlex' | 'web'
    raw_path        TEXT,            -- relative path under {matter_dir}/raw/
    fetch_url       TEXT,
    fetch_date      TEXT,
    canonical_citation TEXT,         -- e.g. "531 U.S. 98" or "Ley Orgánica 3/2007"
    title           TEXT,
    court           TEXT,
    jurisdiction    TEXT,
    decided_date    TEXT,
    doc_metadata    TEXT,            -- JSON blob for source-specific fields
    created_at      TEXT DEFAULT (datetime('now'))
);

-- Chunks with section-aware boundaries
CREATE TABLE chunks (
    id              INTEGER PRIMARY KEY,
    document_id     TEXT REFERENCES documents(id),
    content         TEXT NOT NULL,
    section_path    TEXT,            -- e.g. "Part II > Section 3 > Holding"
    start_offset    INTEGER,         -- byte offset in raw document
    end_offset      INTEGER,
    chunk_index     INTEGER,         -- ordering within document
    token_count     INTEGER,
    summary_prefix  TEXT,            -- SAC: document-level summary prepended before embedding
    created_at      TEXT DEFAULT (datetime('now'))
);

-- FTS5 index for BM25 lexical search
CREATE VIRTUAL TABLE chunks_fts USING fts5(
    content,
    section_path,
    content=chunks,
    content_rowid=id
);

-- sqlite-vec index for dense vector search
-- (created via sqlite-vec API; stores embeddings linked to chunk IDs)

-- Citation graph
CREATE TABLE citations (
    id              INTEGER PRIMARY KEY,
    from_chunk_id   INTEGER REFERENCES chunks(id),
    to_document_id  TEXT REFERENCES documents(id),  -- what is being cited
    citation_text   TEXT NOT NULL,                   -- raw citation string
    citation_type   TEXT,                            -- 'case' | 'statute' | 'regulation' | 'secondary'
    verified_status TEXT,                            -- 'verified' | 'not_found' | 'ambiguous' | 'invalid' | NULL
    verified_at     TEXT,
    courtlistener_cluster_id INTEGER                 -- if verified against CourtListener
);

-- Clarification ledger
CREATE TABLE clarifications (
    id              INTEGER PRIMARY KEY,
    matter_id       TEXT REFERENCES matter(id),
    field           TEXT NOT NULL,   -- 'jurisdiction' | 'governing_law' | 'timeline' | 'procedural_posture' | etc.
    question        TEXT NOT NULL,
    answer          TEXT,
    status          TEXT DEFAULT 'open',  -- 'open' | 'answered' | 'assumed'
    created_at      TEXT DEFAULT (datetime('now')),
    answered_at     TEXT
);

-- Research memos (AI outputs, explicitly separated)
CREATE TABLE memos (
    id              INTEGER PRIMARY KEY,
    matter_id       TEXT REFERENCES matter(id),
    query           TEXT NOT NULL,
    content         TEXT NOT NULL,
    citations_used  TEXT,           -- JSON array of citation IDs
    unresolved      TEXT,           -- JSON array of flagged assumptions
    model           TEXT,           -- which LLM produced this
    created_at      TEXT DEFAULT (datetime('now'))
);
```

### Filesystem Layout (per matter)

```
~/.legal-agent/matters/{matter_id}/
├── matter.db           # SQLite database (schema above)
├── raw/                # Raw document files
│   ├── uploads/        # User-provided PDFs, docs
│   ├── emails/         # Pasted email threads (.txt)
│   ├── authorities/    # Fetched court opinions, statutes
│   └── web/            # Allowlisted web fetches
└── exports/            # Generated memos, reports
```

---

## Chunking Strategy

### Rules

1. **512-token target size**, measured by the embedding model's tokenizer.
2. **Section-aware boundaries.** Parse document structure first (headings, articles, holdings, dicta, footnotes). Never split mid-section if the section is under 512 tokens. Split within sections only when they exceed the limit.
3. **Footnotes stay with parent.** A footnote is appended to the chunk containing its reference, even if this pushes slightly over 512 tokens.
4. **One chunk = one citable location.** Every chunk must map to exactly one section path and byte range in the source document. Multi-section chunks cause citation ambiguity.
5. **10-15% overlap** between consecutive chunks within the same section, to preserve context across boundaries.
6. **Summary-Augmented Chunking (SAC).** Before embedding, prepend a 1-2 sentence document-level summary to each chunk. This reduces document-level retrieval mismatch without inflating storage (the summary is used at embedding time, optionally stored in `summary_prefix`).
7. **Structural metadata per chunk.** Extract and store: `section_path`, `start_offset`, `end_offset`, `chunk_index`. This enables precise citation back to the source.

### Parser Priority

| Format | Parser | Notes |
|--------|--------|-------|
| PDF | pdfplumber or PyMuPDF | Preserve page numbers, headings, tables |
| HTML | BeautifulSoup + structure extraction | For CourtListener opinions, BOE legislation |
| Plain text | Regex-based section detection | For pasted narratives, email threads |
| Email threads | Custom parser | Split by sender/date, preserve thread structure |

---

## Embedding Model

**Primary: voyage-law-2**

- $0.12/M tokens, first 50M tokens free
- 1,024 dimensions, 16K token context (handles full opinions in a single pass for summary generation)
- Trained on 1 trillion legal tokens across US, Chinese, German, Indian jurisdictions
- +6% over OpenAI text-embedding-3-large on legal retrieval benchmarks; +15% on long-context legal retrieval
- Legal RAG Bench showed legal-specific embeddings yield 90% retrieval accuracy vs 56% for general-purpose models. Retrieval sets the ceiling for the entire system.

**Fallback: local embedding via Ollama** (e.g., `nomic-embed-text`) for `--local` mode. Lower legal-specific accuracy but keeps all data on-device.

---

## Retrieval Pipeline

### Hybrid Search with RRF

```
Query
  │
  ├─► BM25 via FTS5
  │     Strength: exact citations, party names, statute sections, legal terms of art
  │     Returns: ranked chunk IDs with BM25 scores
  │
  ├─► Dense vector via sqlite-vec (cosine distance)
  │     Strength: conceptual similarity ("wrongful termination" ↔ "unfair dismissal")
  │     Returns: ranked chunk IDs with cosine scores
  │
  └─► Reciprocal Rank Fusion (k=60)
        score = w_fts / (k + fts_rank) + w_vec / (k + vec_rank)
        │
        ▼
      Top-N candidates
        │
        ▼
      Cross-encoder reranking (optional, improves precision)
        │
        ▼
      Final top-k chunks passed to agent
```

### Metadata Filtering

All retrieval queries can be filtered by:
- `jurisdiction` (partition key — always filter first)
- `doc_class` (user_fact vs authority)
- `source_type` (courtlistener, govinfo, boe, etc.)
- `decided_date` range
- `court` level (supreme, appellate, trial)

### Context Window Management

- **Single long document (50-200 pages):** hierarchical chunking + SAC handles this at retrieval time. For final synthesis, use Claude's large context window.
- **Cross-document synthesis:** map-reduce pattern. Extract key holdings/reasoning per document in parallel, then reduce into combined analysis with conflict identification.
- **Iterative refinement:** if the agent's initial retrieval is insufficient, it refines the query and retrieves more before generating.

---

## Source Connectors

### CourtListener (US Federal + State)

- **API:** `https://www.courtlistener.com/api/rest/v4/`
- **Auth:** HTTP Token (free account required)
- **Rate limit:** 5,000 requests/hour
- **Key endpoints:**
  - `/search/` — full-text search across opinions, with Django-style filters
  - `/opinions/` — individual opinion text (HTML with citations, plain text)
  - `/clusters/` — opinion clusters (majority, dissent, concurrence)
  - `/citation-lookup/` — POST endpoint: validates citations against 18M+ database. **Critical for hallucination prevention.** Accepts up to 64K chars of text, returns normalized citations with status codes (200=found, 404=valid but not in DB, 400=invalid reporter, 300=ambiguous)
  - `/citations/` — citation network traversal
- **Coverage:** 3,358 jurisdictions, 18M+ citations, nearly 500M PACER/RECAP objects
- **Python SDK:** `pip install courtlistener-api-client`
- **Existing MCP server:** `courtlistener-mcp` (GitHub) already implements caching and rate limiting

### GovInfo (US Federal Statutes, Regulations, Federal Register)

- **API:** `https://api.govinfo.gov/`
- **Auth:** API key from api.data.gov (free)
- **Rate limit:** 36,000 requests/hour, 40 requests/second
- **Key collections:** USCODE, CFR, FR, BILLS, PLAW, USCOURTS
- **Key endpoints:**
  - `POST /search` — full search with sort by score, date, title
  - `GET /packages/{id}/summary` — metadata with download links
  - `GET /packages/{id}/granules` — sub-document components
- **Content formats:** txt, xml, pdf, MODS metadata
- **Note:** GovInfo has an MCP server in public preview

### BOE (Spain — Legislation)

- **API:** `https://www.boe.es/datosabiertos/api/`
- **Auth:** None (open access)
- **Rate limit:** Undocumented (open access, likely generous)
- **Key endpoints:**
  - `/legislacion-consolidada` — search norms with date/text filters
  - `/legislacion-consolidada/id/{id}/texto` — full consolidated text
  - `/legislacion-consolidada/id/{id}/texto/bloque/{id_bloque}` — **block-level text access** (enables precise section retrieval)
  - `/legislacion-consolidada/id/{id}/metadatos` — ELI metadata for cross-EU normalization
- **Response formats:** XML (default), JSON (search/metadata)
- **Parsing:** Canary (GitHub) parses BOE XML into hierarchical AST (libro → titulo → capitulo → seccion → articulo → parrafo)

### EUR-Lex (EU Overlay)

- **API:** CELLAR SPARQL endpoint
- **Auth:** None
- **Constraints:** 60s query timeout, <5 concurrent connections per IP
- **Python package:** `pip install eurlex`
- **Use for:** EU regulations and directives that overlay Spanish domestic law

### Spain Case Law (CENDOJ) — v1 Workaround

CENDOJ reuse terms are unclear for automation. **v1 approach:** support manual upload of case PDFs the user obtains themselves. Extract metadata (court, date, parties, ECLI) on ingest using `parse_ecli`. Revisit automation in a later version after confirming compliance.

### Controlled Web Search

- Agent proposes search queries; user approves before execution
- Results ingested only from a configurable allowlist of trusted domains
- Each web fetch stored with URL, fetch date, and domain in `documents` table

### Caching and Resilience

- **Cache:** diskcache (SQLite-backed, thread-safe, persists across restarts)
  - Case law: 30-day TTL
  - Search results: 10-minute TTL
  - Legislation: 7-day TTL
- **Retry:** tenacity with exponential backoff (min 2s, max 60s, 5 attempts)
- **Pagination:** cursor-based for CourtListener, `offsetMark` for GovInfo, `offset/limit` for BOE

---

## Citation Verification Pipeline

Every citation in agent output is verified before being presented to the user.

```
LLM generates response with structured output (tool_use)
  │
  ├─► Extract citations via eyecite
  │     Recognizes: full case cites, short form, supra, id., statutory cites
  │     Resolves short/supra/id to their full antecedents
  │
  ├─► Verify against CourtListener Citation Lookup API
  │     POST text blob → returns normalized citations with status codes
  │     Flag: 404 (not in DB), 400 (invalid reporter), 300 (ambiguous)
  │
  ├─► Verify chunk-ID references exist in retrieval results
  │     Structured output forces the LLM to cite specific chunk IDs
  │     Reject any chunk ID not in the retrieval set
  │
  ├─► NLI entailment check (separate LLM call)
  │     For each (claim, cited passage) pair:
  │     "Does passage X actually support claim Y?"
  │     Flag claims where entailment fails
  │
  └─► Final output
        ✓ Verified citations presented normally
        ⚠ Unverified citations flagged with reason
        ✗ Failed citations removed, noted as "insufficient support"
```

### Spanish/EU Citation Handling

- Use `parse_ecli` for ECLI identifier parsing
- BOE legislation cited by ELI identifier where available
- Manual verification against BOE API for Spanish statutes

---

## Clarification Ledger

### Research Brief Schema

Before beginning research, the agent assesses whether it has sufficient context. The research brief defines the minimum required fields:

| Field | Required? | Example |
|-------|-----------|---------|
| Jurisdiction(s) | Yes | US federal, Delaware, Spain |
| Legal issue | Yes | Employment non-compete enforceability |
| Parties | Recommended | Employer (DE corp), Employee (remote from Spain) |
| Timeline | Recommended | Contract signed 2023-06, termination 2025-01 |
| Governing law clause | If exists | Contract specifies Delaware law |
| Procedural posture | If litigation | Pre-filing investigation |
| Specific question | Yes | Can the non-compete be enforced against the employee in Spain? |

### Flow

1. User submits a query via `ask` command
2. Agent maps query against the research brief schema
3. If 2+ required/recommended fields are missing or ambiguous: ask up to 3 clarifying questions before proceeding
4. Store completed brief in the `clarifications` table
5. On subsequent queries in the same matter, pre-fill from existing clarifications
6. If retrieved documents reveal conflicting possibilities (e.g., results spanning multiple legal theories), surface the ambiguity rather than choosing one

---

## Privacy and PII Handling

### Cloud LLM Calls

- **Default:** Presidio-based PII detection runs on all text before it is sent to a cloud LLM
- **Redaction mode (`--redact`):** Replace detected entities with consistent placeholders (`PARTY_A`, `DATE_1`, `AMOUNT_1`). Maintain a session-only mapping table (never persisted to disk). Deanonymize the LLM response before displaying.
- **Local mode (`--local`):** Route all LLM calls through Ollama. No data leaves the machine. Lower quality but maximum privacy.

### What Presidio Catches

Standard PII (names, addresses, SSNs, etc.) plus custom recognizers for:
- Case/docket numbers
- Client matter IDs
- Bar numbers
- Court-specific identifiers

### Data at Rest

- All matter data stored under `~/.legal-agent/matters/` with filesystem permissions
- No telemetry, no cloud sync, no analytics
- Export is explicit and user-initiated

---

## Agent Orchestration

### Pattern: Plan-then-Execute with Tool-Calling Loop

The agent uses Claude's native tool-calling (no framework required for v1). If orchestration complexity grows, migrate to LangGraph.

### Agent Loop

```
1. RECEIVE query from user
2. ASSESS research brief completeness
   → If insufficient: ask clarifying questions, return to 1
3. DECOMPOSE query into sub-problems
   e.g., "Is this non-compete enforceable?" →
     a. "What is the current Delaware law on non-compete enforceability?"
     b. "Does Spanish labor law override foreign non-compete clauses?"
     c. "Are there EU directives that affect this?"
4. For each sub-problem:
   a. RETRIEVE via hybrid search (BM25 + vector + RRF)
   b. ASSESS sufficiency of retrieved results
      → If insufficient: refine query, fetch from authority connectors, re-retrieve
   c. EXTRACT relevant holdings, rules, and reasoning from top-k chunks
5. SYNTHESIZE findings across sub-problems
   → Identify conflicts between jurisdictions
   → Flag unresolved assumptions
6. GENERATE research memo with structured output (tool_use)
   → Force citation of specific chunk IDs for every claim
7. VERIFY all citations (eyecite → CourtListener → NLI check)
8. PRESENT memo with verified citations, flagged uncertainties, and disclaimer
```

### Tools Available to the Agent

| Tool | Purpose |
|------|---------|
| `search_matter` | Hybrid retrieval over the current matter's documents |
| `search_courtlistener` | Query CourtListener API |
| `search_govinfo` | Query GovInfo API |
| `search_boe` | Query BOE API |
| `search_eurlex` | Query EUR-Lex SPARQL |
| `search_web` | Propose web search (user-approved) |
| `verify_citation` | Check citation against CourtListener |
| `ask_clarification` | Request missing information from user |
| `read_document` | Read a specific chunk or document by ID |
| `list_facts` | Retrieve the matter's fact profile |
| `list_open_questions` | Check the clarification ledger |

---

## Dependency Stack

### Core

| Package | Purpose |
|---------|---------|
| typer | CLI framework |
| sqlite3 (stdlib) | Database |
| sqlite-vec | Vector search |
| voyageai | Embedding API (voyage-law-2) |
| anthropic | LLM API (Claude) |
| eyecite | US legal citation extraction and resolution |
| pdfplumber | PDF parsing |
| beautifulsoup4 | HTML parsing |
| httpx | Async HTTP client for API connectors |
| diskcache | SQLite-backed response caching |
| tenacity | Retry with exponential backoff |
| presidio-analyzer | PII detection |
| presidio-anonymizer | PII redaction |
| rich | Terminal formatting for memos and search results |

### Optional

| Package | Purpose |
|---------|---------|
| parse-ecli | ECLI identifier parsing (Spanish/EU) |
| eurlex | EUR-Lex SPARQL client |
| ollama | Local LLM fallback |
| sentence-transformers | Local embedding fallback |
| spacy + en_core_web_lg | NER model for Presidio |

---

## CLI Commands

```
legal-agent matter create "Non-Compete Dispute"
legal-agent matter list
legal-agent matter switch <id>
legal-agent matter export <id>

legal-agent ingest upload ./contract.pdf
legal-agent ingest email                    # paste email thread interactively
legal-agent ingest text "Employee was terminated on Jan 15, 2025..."
legal-agent ingest fetch --source courtlistener --query "Delaware non-compete"

legal-agent search "non-compete enforceability Delaware"
legal-agent search --jurisdiction us-de --type authority "consideration requirement"

legal-agent ask "Can the non-compete be enforced against an employee working remotely from Spain?"
legal-agent ask --redact "What are the tax implications for PARTY_A?"
legal-agent ask --local "Summarize the key contract terms"      # Ollama, no cloud calls

legal-agent memo list
legal-agent memo show <id>
legal-agent memo export <id> --format markdown

legal-agent facts list
legal-agent facts add --category issue "Whether Spanish labor law overrides Delaware choice-of-law"
legal-agent clarifications list
```

---

## Milestones

### 1. Matter Shell and Storage

- [ ] Scaffold Python package with pyproject.toml
- [ ] Implement Typer CLI with `matter` subcommands (create, list, switch, export)
- [ ] Create SQLite schema (all tables above)
- [ ] Implement `facts` commands (add, list, update)
- [ ] Set up filesystem layout (`~/.legal-agent/matters/{id}/`)
- [ ] Basic configuration (API keys, model preferences, default jurisdiction)

### 2. Ingestion, Retrieval, and Evaluation Foundation

- [ ] PDF, HTML, plain text, and email thread parsers
- [ ] Section-aware chunking (512-token, hierarchical, overlap)
- [ ] Summary-Augmented Chunking (SAC) — document-level summary prefix
- [ ] FTS5 indexing for BM25 search
- [ ] sqlite-vec embedding and indexing (voyage-law-2)
- [ ] Hybrid retrieval with RRF fusion
- [ ] `search` command (working before any generative features)
- [ ] **Evaluation fixtures from day one:** retrieval precision tests, citation-span matching (LegalBench-RAG pattern), three-way decomposition (correctness / groundedness / retrieval accuracy)

### 3. Authority Connectors

- [ ] CourtListener connector (search, opinions, citation lookup)
- [ ] GovInfo connector (USCODE, CFR, FR search and retrieval)
- [ ] BOE connector (legislation search, block-level text retrieval)
- [ ] EUR-Lex connector (SPARQL queries for EU overlay)
- [ ] Caching layer (diskcache with tiered TTLs)
- [ ] Retry layer (tenacity with exponential backoff)
- [ ] `ingest fetch` command for pulling authorities
- [ ] Citation verification wired into CI (CourtListener Citation Lookup)

### 4. Citation-Grounded Research Agent

- [ ] Agent loop with query decomposition and iterative retrieval
- [ ] Clarification ledger (research brief schema, missing-field detection)
- [ ] Structured output via Claude tool_use (forced chunk-ID citations)
- [ ] Citation verification pipeline (eyecite → CourtListener → NLI)
- [ ] `ask` command with citation-backed responses
- [ ] `memo` commands (list, show, export)
- [ ] PIIRedactor integration (Presidio, `--redact` flag)
- [ ] `--local` mode via Ollama

### 5. Quality, Safety, and Polish

- [ ] Expand evaluation: ambiguity detection tests, unsupported-claim refusal tests
- [ ] Standard disclaimer surface on all memos
- [ ] Output labeling (AI-generated, citations verified/unverified)
- [ ] Cross-encoder reranking (optional, measure impact on retrieval precision)
- [ ] Controlled web search (allowlisted domains, user approval flow)
- [ ] Documentation and usage guide

---

## Validation Criteria

- Given one matter, you can ingest a narrative, several uploaded docs, and pasted email text.
- `search` returns relevant results using hybrid BM25 + vector retrieval before any generative features exist.
- The tool can fetch at least a small authoritative corpus for US federal, Delaware, and Spain.
- A question returns either a citation-backed answer or an explicit "insufficient support" response with suggestions for what to search next.
- Every citation in a memo is verified (eyecite + CourtListener lookup at minimum).
- The system asks clarifying questions when jurisdiction, timeline, or legal posture is materially missing.
- Every generated memo traces back to matter evidence and authority documents stored locally.
- `--redact` mode strips PII before cloud LLM calls and restores it in the response.
- `--local` mode completes a query without any network calls to LLM providers.

---

## Risks to Manage Early

| Risk | Mitigation |
|------|-----------|
| Spain case law (CENDOJ) automation may violate reuse terms | v1: manual upload only; revisit after legal review of terms |
| Uneven free coverage for non-Delaware US state law | Document coverage gaps; allow user to manually supplement |
| Agent sounds confident without sufficient support | Strict evidence policy: refuse unsupported conclusions, flag assumptions, require verified citations |
| Embedding model quality caps retrieval ceiling | Use voyage-law-2 (legal-specific, 90% retrieval accuracy); evaluate against general-purpose models on your corpus |
| Context window limits for multi-document synthesis | Map-reduce pattern for cross-document analysis; iterative refinement for single long documents |
| PII leakage in cloud LLM calls | Presidio redaction by default; `--local` mode for maximum sensitivity |
| Rate limiting on free-tier APIs | diskcache with appropriate TTLs; tenacity retry; respect rate headers |

---

## Key References

- [OLAW (Harvard LIL)](https://github.com/harvard-lil/olaw) — tool-based legal RAG reference architecture
- [eyecite](https://github.com/freelawproject/eyecite) — legal citation extraction (55M+ formats)
- [courtlistener-mcp](https://github.com/blakeox/courtlistener-mcp) — MCP server for CourtListener
- [Legal RAG Bench](https://arxiv.org/abs/2408.10343) — retrieval evaluation benchmark
- [L-MARS](https://arxiv.org/abs/2509.00761) — multi-agent legal research (96% accuracy)
- [Stanford Legal RAG Hallucinations Study](https://dho.stanford.edu/wp-content/uploads/Legal_RAG_Hallucinations.pdf) — 17-33% hallucination in commercial tools
- [sqlite-vec hybrid search patterns](https://alexgarcia.xyz/blog/) — RRF fusion SQL
- [Canary](https://github.com/hadronomy/canary) — BOE XML parser
- [Microsoft Presidio](https://github.com/microsoft/presidio) — PII detection and redaction
