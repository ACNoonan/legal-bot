"""Text and email file ingestion."""

from __future__ import annotations

import secrets
import shutil
from datetime import UTC, datetime
from pathlib import Path

from ..matters.manager import Matter
from ..storage import db
from .chunking import chunk_text

_TEXT_EXT = {".txt", ".md"}
_EMAIL_EXT = {".eml"}
_SUPPORTED = _TEXT_EXT | _EMAIL_EXT


def _generate_doc_id() -> str:
    return secrets.token_hex(8)


def _classify(file_path: Path) -> tuple[str, str, str]:
    """Return (subdir_under_raw, doc_class, source_type)."""
    ext = file_path.suffix.lower()
    if ext in _EMAIL_EXT:
        return ("emails", "user_fact", "email_paste")
    if ext in _TEXT_EXT:
        return ("uploads", "user_fact", "upload")
    raise ValueError(
        f"unsupported file type {ext!r}; supported: {', '.join(sorted(_SUPPORTED))}"
    )


def upload(matter: Matter, file_path: Path, *, title: str | None = None) -> str:
    """Ingest a single text or email file into the matter. Returns the document ID."""
    file_path = file_path.expanduser().resolve()
    if not file_path.exists():
        raise FileNotFoundError(f"file not found: {file_path}")
    if not file_path.is_file():
        raise ValueError(f"not a regular file: {file_path}")

    subdir, doc_class, source_type = _classify(file_path)
    target_dir = matter.raw_dir / subdir
    target_dir.mkdir(parents=True, exist_ok=True)

    target_path = target_dir / file_path.name
    if target_path.exists():
        target_path = target_path.with_name(
            f"{target_path.stem}-{secrets.token_hex(3)}{target_path.suffix}"
        )
    shutil.copy2(file_path, target_path)

    text = target_path.read_text(encoding="utf-8")
    chunks = chunk_text(text)

    doc_id = _generate_doc_id()
    raw_relative = target_path.relative_to(matter.raw_dir.parent).as_posix()
    now = datetime.now(UTC).isoformat(timespec="seconds")

    conn = db.connect(matter.db_path)
    try:
        conn.execute(
            """
            INSERT INTO documents (
                id, matter_id, doc_class, source_type, raw_path, title, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (doc_id, matter.id, doc_class, source_type, raw_relative, title or file_path.stem, now),
        )
        for c in chunks:
            conn.execute(
                """
                INSERT INTO chunks (
                    document_id, content, section_path,
                    start_offset, end_offset, chunk_index, token_count
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    doc_id,
                    c.content,
                    c.section_path,
                    c.start_offset,
                    c.end_offset,
                    c.chunk_index,
                    c.token_count,
                ),
            )
        conn.commit()
    finally:
        conn.close()
    return doc_id
