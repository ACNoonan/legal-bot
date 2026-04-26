"""Smoke tests: matter creation and text/email intake against the Pereira-Volnyx fixtures."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from legal_agent.ingest import text as text_ingest
from legal_agent.matters import manager as matters


def _row_count(db_path: Path, table: str) -> int:
    conn = sqlite3.connect(db_path)
    try:
        return int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    finally:
        conn.close()


def test_create_matter_initializes_storage() -> None:
    m = matters.create("Pereira v. Volnyx")
    assert m.id.startswith("pereira-v-volnyx-")
    assert m.db_path.exists()
    for sub in ("uploads", "emails", "authorities", "web"):
        assert (m.raw_dir / sub).is_dir()
    assert _row_count(m.db_path, "matter") == 1


def test_intake_upload_text(pereira_volnyx_raw: Path) -> None:
    m = matters.create("Pereira v. Volnyx")
    doc_id = text_ingest.upload(m, pereira_volnyx_raw / "uploads/2023-08-offer-letter.txt")
    assert doc_id
    assert _row_count(m.db_path, "documents") == 1
    # Offer letter has multiple paragraphs; chunker should produce several rows.
    assert _row_count(m.db_path, "chunks") >= 3


def test_intake_upload_markdown(pereira_volnyx_raw: Path) -> None:
    m = matters.create("Pereira v. Volnyx")
    doc_id = text_ingest.upload(m, pereira_volnyx_raw / "uploads/pereira-personal-timeline.md")
    assert doc_id
    assert _row_count(m.db_path, "chunks") >= 3


def test_intake_upload_email(pereira_volnyx_raw: Path) -> None:
    m = matters.create("Pereira v. Volnyx")
    doc_id = text_ingest.upload(m, pereira_volnyx_raw / "emails/2024-q1-comp-plan-revision.eml")
    assert doc_id
    # Email lands under emails/, not uploads/.
    conn = sqlite3.connect(m.db_path)
    try:
        row = conn.execute(
            "SELECT raw_path, source_type FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    assert row[0].startswith("raw/emails/")
    assert row[1] == "email_paste"


def test_intake_unsupported_extension_rejected(pereira_volnyx_raw: Path) -> None:
    m = matters.create("Pereira v. Volnyx")
    with pytest.raises(ValueError, match="unsupported file type"):
        text_ingest.upload(m, pereira_volnyx_raw / "uploads/whatsapp-thread.png")


def test_active_matter_pointer_round_trip() -> None:
    m = matters.create("Pereira v. Volnyx")
    matters.set_active(m.id)
    active = matters.get_active()
    assert active is not None
    assert active.id == m.id


def test_set_active_rejects_unknown_matter() -> None:
    with pytest.raises(ValueError, match="matter not found"):
        matters.set_active("does-not-exist-abcdef")


def test_list_matters_lists_what_was_created() -> None:
    m1 = matters.create("Pereira v. Volnyx")
    m2 = matters.create("Other Matter")
    listed = {m.id for m in matters.list_all()}
    assert {m1.id, m2.id} <= listed
