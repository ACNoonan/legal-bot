"""Shared fixtures.

Every test gets an isolated ``LEGAL_AGENT_HOME`` so matters never land in
the user's real home directory.
"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolated_legal_agent_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "legal-agent-home"
    home.mkdir()
    monkeypatch.setenv("LEGAL_AGENT_HOME", str(home))
    return home


@pytest.fixture(scope="session")
def fixtures_root() -> Path:
    return Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def pereira_volnyx_raw(fixtures_root: Path) -> Path:
    return fixtures_root / "matters" / "pereira-volnyx" / "raw"
