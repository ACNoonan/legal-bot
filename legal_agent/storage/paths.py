"""Filesystem layout for matters.

Default root is ``~/.legal-agent``. Override with the ``LEGAL_AGENT_HOME``
environment variable (used by tests to keep matters out of the user's real
home directory).
"""

from __future__ import annotations

import os
from pathlib import Path


def home_dir() -> Path:
    override = os.environ.get("LEGAL_AGENT_HOME")
    if override:
        return Path(override).expanduser().resolve()
    return Path.home() / ".legal-agent"


def matters_dir() -> Path:
    return home_dir() / "matters"


def matter_dir(matter_id: str) -> Path:
    return matters_dir() / matter_id


def matter_db_path(matter_id: str) -> Path:
    return matter_dir(matter_id) / "matter.db"


def matter_raw_dir(matter_id: str) -> Path:
    return matter_dir(matter_id) / "raw"


def matter_exports_dir(matter_id: str) -> Path:
    return matter_dir(matter_id) / "exports"


def state_path() -> Path:
    return home_dir() / "state.toml"
