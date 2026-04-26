"""Interim paragraph-based chunker.

The full plan calls for 512-token, section-aware, SAC-prefixed chunks
measured by the embedding tokenizer. That arrives with the embedding
milestone. Until then we split on paragraphs and cap by character count —
enough to populate ``chunks`` rows so the rest of the pipeline can be built
against real data.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_CHARS_PER_CHUNK = 1800
TOKEN_PER_CHAR_ESTIMATE = 0.25

_PARA_SPLIT = re.compile(r"\n\s*\n")
_HEADING_RE = re.compile(r"^\s*(\d+(?:\.\d+)*\.?\s+[A-Z][^\n]{0,100})\s*$")


@dataclass(frozen=True)
class Chunk:
    content: str
    section_path: str | None
    start_offset: int
    end_offset: int
    chunk_index: int
    token_count: int


def _estimate_tokens(text: str) -> int:
    return max(1, int(len(text) * TOKEN_PER_CHAR_ESTIMATE))


def _split_long(content: str, base_offset: int, *, max_chars: int) -> list[tuple[str, int, int]]:
    if len(content) <= max_chars:
        return [(content, base_offset, base_offset + len(content))]
    pieces: list[tuple[str, int, int]] = []
    cursor = 0
    while cursor < len(content):
        end = min(cursor + max_chars, len(content))
        if end < len(content):
            window = content[cursor:end]
            cut = max(window.rfind(". "), window.rfind("! "), window.rfind("? "))
            if cut > max_chars // 2:
                end = cursor + cut + 1
        piece = content[cursor:end]
        pieces.append((piece, base_offset + cursor, base_offset + end))
        cursor = end
    return pieces


def chunk_text(text: str, *, max_chars: int = MAX_CHARS_PER_CHUNK) -> list[Chunk]:
    chunks: list[Chunk] = []
    current_section: str | None = None
    chunk_index = 0
    cursor = 0

    for paragraph in _PARA_SPLIT.split(text):
        if not paragraph.strip():
            cursor += len(paragraph) + 2
            continue

        start = text.find(paragraph, cursor)
        if start < 0:
            start = cursor
        end = start + len(paragraph)
        cursor = end

        heading_match = _HEADING_RE.match(paragraph.strip())
        if heading_match:
            current_section = heading_match.group(1).strip().rstrip(".")

        for content, c_start, c_end in _split_long(paragraph, start, max_chars=max_chars):
            stripped = content.strip()
            if not stripped:
                continue
            chunks.append(
                Chunk(
                    content=stripped,
                    section_path=current_section,
                    start_offset=c_start,
                    end_offset=c_end,
                    chunk_index=chunk_index,
                    token_count=_estimate_tokens(stripped),
                )
            )
            chunk_index += 1
    return chunks
