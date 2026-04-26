"""Event extraction: ingested document text → ``events`` table rows.

v0.1: per-document extraction (not per-chunk). The model receives the full
document text and emits one or more ``ExtractedEvent`` records via a forced
tool call. Each event carries a verbatim quote which we string-match back to
the source to compute offsets and the containing chunk. If a quote cannot be
anchored, the event is still inserted but its confidence is downgraded.

Source-anchoring is a non-negotiable invariant of the timeline-first plan,
so unanchored events are deliberately persisted (not dropped) but flagged so
the user sees them during ``timeline review``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Literal

import anthropic
from pydantic import BaseModel, Field

from ..llm.client import EXTRACTION_MODEL, get_client
from ..llm.extract import extract_list
from ..matters.manager import Matter
from ..storage import db


class ExtractedEvent(BaseModel):
    """One dated event extracted from a source document."""

    event_date: str | None = Field(
        default=None,
        description=(
            "ISO 8601 date when the event occurred. 'YYYY-MM-DD' for day precision; "
            "use the first of the month/year for coarser precisions. "
            "Set to null only if the date is genuinely unknown."
        ),
    )
    date_precision: Literal["day", "month", "year", "range", "unknown"] = Field(
        description=(
            "How precisely the date is known. 'day' for a specific date; "
            "'month' if only month/year; 'year' if only the year; "
            "'range' if it spans a period (set date_end); "
            "'unknown' if no date can be inferred."
        )
    )
    date_end: str | None = Field(
        default=None,
        description="ISO 8601 end date if date_precision == 'range', otherwise null.",
    )
    description: str = Field(
        description=(
            "One-sentence factual description of what happened, in past tense. "
            "Avoid legal characterization (e.g. 'breach', 'wrongful', 'fraudulent') "
            "unless the source uses that word."
        )
    )
    actor_names: list[str] = Field(
        default_factory=list,
        description="Names of parties or individuals involved, as written in the source.",
    )
    quote: str = Field(
        description=(
            "Contiguous verbatim quote from the source document evidencing the event. "
            "Must appear character-for-character in the source. "
            "Keep it to one or two sentences. Required."
        )
    )
    confidence: Literal["asserted", "inferred", "disputed"] = Field(
        description=(
            "'asserted' if the source directly states the event happened on the given date. "
            "'inferred' if the date or fact is implied but not directly stated. "
            "'disputed' if the source explicitly contradicts another known account."
        )
    )


SYSTEM_PROMPT = """\
You are a meticulous legal-research assistant building a chronological case
timeline. Your job is to extract every discrete dated event from a source
document and record each one via the record_items tool.

An "event" is anything that:
- Has a date (specific, approximate, or implied from context)
- Describes something that happened, or a state change between parties
- Could matter for legal analysis: contract signed, payment made, notice
  given, deadline triggered, communication sent, employment started or
  terminated, deal closed, decision made.

Rules:
- Call the tool exactly once with an items array containing every event
  you find.
- For each event, the quote field must be a contiguous verbatim quote
  from the source document. Copy character-for-character including
  punctuation. The quote should make the event obvious to a reader.
- Prefer fewer well-grounded events to many speculative ones. If a date
  is genuinely unknown, set date_precision to "unknown" and event_date
  to null.
- Do not extract events that are not in the document. Do not extrapolate
  or invent.
- Do not characterize events legally (avoid words like "breach",
  "wrongful", "fraudulent") unless those words appear in the source.
- If the document references an event that occurred elsewhere (e.g. a
  letter dated last March), record it — the date and source sentence
  are what matter.

Empty array is acceptable if the document contains no datable events.
"""


@dataclass(frozen=True)
class EventInsertResult:
    """Outcome of inserting one extracted event."""

    event_id: int
    chunk_id: int | None
    anchored: bool
    confidence: str


@dataclass(frozen=True)
class _ChunkSpan:
    chunk_id: int
    start_offset: int
    end_offset: int


def _find_quote_offset(source: str, quote: str) -> tuple[int, int] | None:
    """Locate ``quote`` in ``source``. Try exact match first, then whitespace-normalized."""
    idx = source.find(quote)
    if idx >= 0:
        return idx, idx + len(quote)

    # Whitespace-collapse fallback. Build a normalized source with an index map
    # back to original character positions.
    norm_chars: list[str] = []
    norm_to_orig: list[int] = []
    prev_was_space = False
    for i, ch in enumerate(source):
        if ch.isspace():
            if prev_was_space:
                continue
            norm_chars.append(" ")
            norm_to_orig.append(i)
            prev_was_space = True
        else:
            norm_chars.append(ch)
            norm_to_orig.append(i)
            prev_was_space = False
    norm_source = "".join(norm_chars)
    norm_quote = re.sub(r"\s+", " ", quote).strip()
    if not norm_quote:
        return None

    nidx = norm_source.find(norm_quote)
    if nidx < 0:
        return None
    start_orig = norm_to_orig[nidx]
    end_norm_idx = nidx + len(norm_quote) - 1
    if end_norm_idx >= len(norm_to_orig):
        return None
    end_orig = norm_to_orig[end_norm_idx] + 1
    return start_orig, end_orig


def _find_chunk_at(chunks: list[_ChunkSpan], offset: int) -> int | None:
    for c in chunks:
        if c.start_offset <= offset < c.end_offset:
            return c.chunk_id
    return None


def extract_events_for_document(
    matter: Matter,
    document_id: str,
    *,
    client: anthropic.Anthropic | None = None,
    model: str = EXTRACTION_MODEL,
) -> list[EventInsertResult]:
    """Extract events from one document and insert them into the events table.

    ``client`` is injectable for testing. When omitted, a live Anthropic client
    is constructed (requires ``ANTHROPIC_API_KEY``).
    """
    if client is None:
        client = get_client()

    conn = db.connect(matter.db_path)
    try:
        doc_row = conn.execute(
            "SELECT id, raw_path, title FROM documents WHERE id = ? AND matter_id = ?",
            (document_id, matter.id),
        ).fetchone()
        if not doc_row:
            raise ValueError(f"document not found in matter {matter.id}: {document_id}")
        chunk_rows = conn.execute(
            "SELECT id, start_offset, end_offset FROM chunks "
            "WHERE document_id = ? ORDER BY chunk_index",
            (document_id,),
        ).fetchall()
    finally:
        conn.close()

    raw_path = matter.raw_dir.parent / doc_row["raw_path"]
    text = raw_path.read_text(encoding="utf-8")
    chunks = [_ChunkSpan(r["id"], r["start_offset"], r["end_offset"]) for r in chunk_rows]

    user_content = [
        {
            "type": "text",
            "text": (
                f"Document title: {doc_row['title'] or '(untitled)'}\n"
                f"Document id: {doc_row['id']}\n\n"
                "--- BEGIN DOCUMENT ---\n"
                f"{text}\n"
                "--- END DOCUMENT ---\n\n"
                "Extract every discrete dated event from this document, "
                "following the rules in your instructions."
            ),
        }
    ]

    events, _usage = extract_list(
        client,
        ExtractedEvent,
        model=model,
        system=SYSTEM_PROMPT,
        user_content=user_content,
        tool_name="record_events",
        tool_description=(
            "Record all dated events extracted from the document. "
            "Pass an empty items array if the document contains no events."
        ),
    )

    return _insert_events(matter, document_id, text, chunks, events)


def _insert_events(
    matter: Matter,
    document_id: str,
    source_text: str,
    chunks: list[_ChunkSpan],
    events: list[ExtractedEvent],
) -> list[EventInsertResult]:
    results: list[EventInsertResult] = []
    conn = db.connect(matter.db_path)
    try:
        for ev in events:
            offset = _find_quote_offset(source_text, ev.quote)
            chunk_id: int | None = None
            source_span: str | None = None
            anchored = False
            confidence = ev.confidence
            if offset is not None:
                start, end = offset
                chunk_id = _find_chunk_at(chunks, start)
                source_span = json.dumps(
                    {"start_offset": start, "end_offset": end, "quote": ev.quote}
                )
                anchored = True
            else:
                # Quote could not be located — keep the event but downgrade.
                confidence = "inferred"

            cursor = conn.execute(
                """
                INSERT INTO events (
                    matter_id, event_date, date_precision, date_end,
                    description, actor_party_ids, source_doc_id, source_chunk_id,
                    source_span, confidence
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    matter.id,
                    ev.event_date,
                    ev.date_precision,
                    ev.date_end,
                    ev.description,
                    json.dumps(ev.actor_names),
                    document_id,
                    chunk_id,
                    source_span,
                    confidence,
                ),
            )
            results.append(
                EventInsertResult(
                    event_id=int(cursor.lastrowid or 0),
                    chunk_id=chunk_id,
                    anchored=anchored,
                    confidence=confidence,
                )
            )
        conn.commit()
    finally:
        conn.close()
    return results


def list_documents_for_extraction(matter: Matter) -> list[tuple[str, str | None]]:
    """Return (document_id, title) for every user_fact document in the matter."""
    conn = db.connect(matter.db_path)
    try:
        rows = conn.execute(
            "SELECT id, title FROM documents WHERE matter_id = ? AND doc_class = 'user_fact' "
            "ORDER BY created_at",
            (matter.id,),
        ).fetchall()
    finally:
        conn.close()
    return [(r["id"], r["title"]) for r in rows]
