"""Anthropic client setup and default model assignments.

Per the project plan:
- Opus 4.7 for standing-brief synthesis and final issue research
- Sonnet 4.6 for high-quality extraction (events, parties, issues)
- Haiku 4.5 for high-volume cheap classification (NLI fallback, triage)
"""

from __future__ import annotations

import os

import anthropic

DEFAULT_OPUS = "claude-opus-4-7"
DEFAULT_SONNET = "claude-sonnet-4-6"
DEFAULT_HAIKU = "claude-haiku-4-5"

EXTRACTION_MODEL = DEFAULT_SONNET
SYNTHESIS_MODEL = DEFAULT_OPUS
TRIAGE_MODEL = DEFAULT_HAIKU


class MissingAPIKey(RuntimeError):
    """Raised when the Anthropic API key isn't configured."""


def get_client(api_key: str | None = None) -> anthropic.Anthropic:
    """Build an Anthropic client. Reads ANTHROPIC_API_KEY from env if not given.

    Raises MissingAPIKey with a friendly message if no key is available.
    """
    key = api_key or os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise MissingAPIKey(
            "ANTHROPIC_API_KEY is not set. "
            "Get a key from https://console.anthropic.com/ and either:\n"
            "  - export ANTHROPIC_API_KEY=sk-ant-...\n"
            "  - or pass --api-key on the CLI (when supported)."
        )
    return anthropic.Anthropic(api_key=key)
