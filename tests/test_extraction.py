"""Event extraction tests with a faked Anthropic client.

The fake client returns scripted responses so the validation/retry path,
quote anchoring, and DB insertion can be exercised without real API calls.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from legal_agent.extraction import events as event_extraction
from legal_agent.extraction.events import (
    ExtractedEvent,
    _ChunkSpan,
    _find_chunk_at,
    _find_quote_offset,
)
from legal_agent.ingest import text as text_ingest
from legal_agent.llm.extract import ExtractionError, extract_list
from legal_agent.matters import manager as matters

# ---------------------------------------------------------------------------
# Fake Anthropic client
# ---------------------------------------------------------------------------

class FakeMessages:
    def __init__(self, responses: list[Any]) -> None:
        self._queue = list(responses)
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if not self._queue:
            raise RuntimeError("FakeMessages: no more scripted responses")
        return self._queue.pop(0)


class FakeClient:
    def __init__(self, responses: list[Any]) -> None:
        self.messages = FakeMessages(responses)


def _tool_use(
    name: str, input_data: dict[str, Any], *, block_id: str = "toolu_01"
) -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", id=block_id, name=name, input=input_data)


def _text_block(text: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=text)


def _response(*blocks: Any, stop_reason: str = "tool_use") -> SimpleNamespace:
    return SimpleNamespace(
        content=list(blocks),
        stop_reason=stop_reason,
        usage=SimpleNamespace(
            input_tokens=10, output_tokens=10,
            cache_read_input_tokens=0, cache_creation_input_tokens=0,
        ),
    )


# ---------------------------------------------------------------------------
# _find_quote_offset
# ---------------------------------------------------------------------------

def test_find_quote_offset_exact_match() -> None:
    src = "The contract was signed on August 12, 2023 in Madrid."
    quote = "signed on August 12, 2023"
    result = _find_quote_offset(src, quote)
    assert result is not None
    start, end = result
    assert src[start:end] == quote


def test_find_quote_offset_whitespace_normalized() -> None:
    src = "Section 7.1 Non-Competition.\n\n   During  the term of\nemployment, Employee shall not."
    # LLM might produce the quote with normalized single spaces.
    quote = "During the term of employment, Employee shall not."
    result = _find_quote_offset(src, quote)
    assert result is not None
    start, end = result
    # Span back into original text should contain the quoted content (with extra whitespace).
    assert "During" in src[start:end] and "Employee shall not" in src[start:end]


def test_find_quote_offset_returns_none_on_miss() -> None:
    src = "Something completely unrelated."
    assert _find_quote_offset(src, "this phrase is not in the source") is None


# ---------------------------------------------------------------------------
# _find_chunk_at
# ---------------------------------------------------------------------------

def test_find_chunk_at_locates_containing_chunk() -> None:
    chunks = [
        _ChunkSpan(chunk_id=1, start_offset=0, end_offset=100),
        _ChunkSpan(chunk_id=2, start_offset=100, end_offset=250),
        _ChunkSpan(chunk_id=3, start_offset=250, end_offset=400),
    ]
    assert _find_chunk_at(chunks, 50) == 1
    assert _find_chunk_at(chunks, 100) == 2
    assert _find_chunk_at(chunks, 249) == 2
    assert _find_chunk_at(chunks, 250) == 3
    assert _find_chunk_at(chunks, 9999) is None


# ---------------------------------------------------------------------------
# extract_list helper
# ---------------------------------------------------------------------------

class _Item(ExtractedEvent):
    pass


def _valid_event_input(quote: str = "signed on August 12, 2023") -> dict[str, Any]:
    return {
        "event_date": "2023-08-12",
        "date_precision": "day",
        "date_end": None,
        "description": "Contract signed in Madrid.",
        "actor_names": ["Volnyx Labs", "Marisol Pereira"],
        "quote": quote,
        "confidence": "asserted",
    }


def test_extract_list_happy_path() -> None:
    client = FakeClient(
        [_response(_tool_use("record_events", {"items": [_valid_event_input()]}))]
    )
    items, usage = extract_list(
        client,  # type: ignore[arg-type]
        ExtractedEvent,
        model="claude-sonnet-4-6",
        system="test",
        user_content=[{"type": "text", "text": "test"}],
        tool_name="record_events",
    )
    assert len(items) == 1
    assert items[0].event_date == "2023-08-12"
    assert usage is not None


def test_extract_list_empty_array_is_allowed() -> None:
    client = FakeClient([_response(_tool_use("record_events", {"items": []}))])
    items, _usage = extract_list(
        client,  # type: ignore[arg-type]
        ExtractedEvent,
        model="claude-sonnet-4-6",
        system="test",
        user_content=[{"type": "text", "text": "test"}],
        tool_name="record_events",
    )
    assert items == []


def test_extract_list_retries_on_validation_error() -> None:
    bad_input = {"event_date": "2023-08-12"}  # missing required fields
    client = FakeClient(
        [
            _response(_tool_use("record_events", {"items": [bad_input]})),
            _response(_tool_use("record_events", {"items": [_valid_event_input()]})),
        ]
    )
    items, _usage = extract_list(
        client,  # type: ignore[arg-type]
        ExtractedEvent,
        model="claude-sonnet-4-6",
        system="test",
        user_content=[{"type": "text", "text": "test"}],
        tool_name="record_events",
        max_retries=1,
    )
    assert len(items) == 1
    # Two API calls: first failed, second succeeded
    assert len(client.messages.calls) == 2
    # Retry message should be a tool_result with is_error=True
    retry_messages = client.messages.calls[1]["messages"]
    assert retry_messages[-1]["role"] == "user"
    assert retry_messages[-1]["content"][0]["type"] == "tool_result"
    assert retry_messages[-1]["content"][0]["is_error"] is True


def test_extract_list_exhausts_retries_and_raises() -> None:
    bad_input = {"event_date": "2023-08-12"}
    client = FakeClient(
        [_response(_tool_use("record_events", {"items": [bad_input]}))] * 3
    )
    with pytest.raises(ExtractionError, match="validation failed"):
        extract_list(
            client,  # type: ignore[arg-type]
            ExtractedEvent,
            model="claude-sonnet-4-6",
            system="test",
            user_content=[{"type": "text", "text": "test"}],
            tool_name="record_events",
            max_retries=2,
        )


def test_extract_list_raises_when_no_tool_use_block() -> None:
    client = FakeClient([_response(_text_block("I refuse"), stop_reason="end_turn")])
    with pytest.raises(ExtractionError, match="did not call tool"):
        extract_list(
            client,  # type: ignore[arg-type]
            ExtractedEvent,
            model="claude-sonnet-4-6",
            system="test",
            user_content=[{"type": "text", "text": "test"}],
            tool_name="record_events",
        )


# ---------------------------------------------------------------------------
# extract_events_for_document — end-to-end with fake client
# ---------------------------------------------------------------------------

def test_extract_events_anchors_to_chunk_and_inserts(pereira_volnyx_raw: Path) -> None:
    m = matters.create("Pereira v. Volnyx")
    doc_id = text_ingest.upload(m, pereira_volnyx_raw / "uploads/2023-08-offer-letter.txt")

    # Real text from the offer letter that will be quoted by our fake LLM.
    quote = "tentative start date of September 5, 2023"
    fake_event = _valid_event_input(quote=quote)
    fake_event.update(
        event_date="2023-09-05",
        description="Pereira's tentative employment start date.",
        actor_names=["Marisol Pereira", "Volnyx Labs, Inc."],
    )
    client = FakeClient(
        [_response(_tool_use("record_events", {"items": [fake_event]}))]
    )

    results = event_extraction.extract_events_for_document(m, doc_id, client=client)  # type: ignore[arg-type]
    assert len(results) == 1
    assert results[0].anchored is True
    assert results[0].chunk_id is not None
    assert results[0].confidence == "asserted"

    # DB inspection
    conn = sqlite3.connect(m.db_path)
    try:
        row = conn.execute(
            "SELECT event_date, description, source_chunk_id, source_span, confidence "
            "FROM events WHERE id = ?",
            (results[0].event_id,),
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    assert row[0] == "2023-09-05"
    assert "September 5" in row[1] or "tentative" in row[1]
    assert row[2] == results[0].chunk_id
    span = json.loads(row[3])
    assert span["quote"] == quote
    assert span["start_offset"] >= 0
    assert span["end_offset"] > span["start_offset"]
    assert row[4] == "asserted"


def test_extract_events_unanchored_quote_downgrades_confidence(pereira_volnyx_raw: Path) -> None:
    m = matters.create("Pereira v. Volnyx")
    doc_id = text_ingest.upload(m, pereira_volnyx_raw / "uploads/2023-08-offer-letter.txt")

    # Quote that does NOT appear in the offer letter.
    fake_event = _valid_event_input(quote="this exact sentence is not in the document at all")
    fake_event["confidence"] = "asserted"
    client = FakeClient(
        [_response(_tool_use("record_events", {"items": [fake_event]}))]
    )

    results = event_extraction.extract_events_for_document(m, doc_id, client=client)  # type: ignore[arg-type]
    assert len(results) == 1
    assert results[0].anchored is False
    assert results[0].chunk_id is None
    # asserted → inferred when we cannot anchor
    assert results[0].confidence == "inferred"


def test_extract_events_zero_events_inserts_nothing(pereira_volnyx_raw: Path) -> None:
    m = matters.create("Pereira v. Volnyx")
    doc_id = text_ingest.upload(m, pereira_volnyx_raw / "uploads/2023-08-offer-letter.txt")
    client = FakeClient([_response(_tool_use("record_events", {"items": []}))])

    results = event_extraction.extract_events_for_document(m, doc_id, client=client)  # type: ignore[arg-type]
    assert results == []
    conn = sqlite3.connect(m.db_path)
    try:
        n = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    finally:
        conn.close()
    assert n == 0


def test_extract_events_unknown_document_raises() -> None:
    m = matters.create("Pereira v. Volnyx")
    client = FakeClient([])
    with pytest.raises(ValueError, match="document not found"):
        event_extraction.extract_events_for_document(
            m, "nope-not-a-real-doc", client=client  # type: ignore[arg-type]
        )


def test_list_documents_for_extraction(pereira_volnyx_raw: Path) -> None:
    m = matters.create("Pereira v. Volnyx")
    text_ingest.upload(m, pereira_volnyx_raw / "uploads/2023-08-offer-letter.txt")
    text_ingest.upload(m, pereira_volnyx_raw / "emails/2024-q1-comp-plan-revision.eml")
    docs = event_extraction.list_documents_for_extraction(m)
    assert len(docs) == 2
