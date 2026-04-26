"""Matter lifecycle: create, list, get, set/get active."""

from __future__ import annotations

import json
import secrets
import tomllib
from dataclasses import dataclass
from pathlib import Path

from ..storage import db, paths


@dataclass(frozen=True)
class Matter:
    id: str
    name: str
    status: str
    db_path: Path
    raw_dir: Path


def _slugify(name: str) -> str:
    slug = "".join(c if c.isalnum() else "-" for c in name.lower())
    slug = "-".join(filter(None, slug.split("-")))[:32]
    return slug or "matter"


def _generate_matter_id(name: str) -> str:
    return f"{_slugify(name)}-{secrets.token_hex(3)}"


def _build(matter_id: str, name: str, status: str = "active") -> Matter:
    return Matter(
        id=matter_id,
        name=name,
        status=status,
        db_path=paths.matter_db_path(matter_id),
        raw_dir=paths.matter_raw_dir(matter_id),
    )


def create(name: str, *, jurisdictions: list[str] | None = None) -> Matter:
    matter_id = _generate_matter_id(name)
    matter = _build(matter_id, name)

    for sub in ("uploads", "emails", "authorities", "web"):
        (matter.raw_dir / sub).mkdir(parents=True, exist_ok=True)
    paths.matter_exports_dir(matter_id).mkdir(parents=True, exist_ok=True)

    db.initialize(matter.db_path)
    conn = db.connect(matter.db_path)
    try:
        conn.execute(
            "INSERT INTO matter (id, name, jurisdictions) VALUES (?, ?, ?)",
            (matter_id, name, json.dumps(jurisdictions or [])),
        )
        conn.commit()
    finally:
        conn.close()
    return matter


def get(matter_id: str) -> Matter | None:
    db_path = paths.matter_db_path(matter_id)
    if not db_path.exists():
        return None
    conn = db.connect(db_path)
    try:
        row = conn.execute("SELECT id, name, status FROM matter").fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return _build(row["id"], row["name"], status=row["status"])


def list_all() -> list[Matter]:
    base = paths.matters_dir()
    if not base.exists():
        return []
    out: list[Matter] = []
    for d in sorted(p for p in base.iterdir() if p.is_dir()):
        m = get(d.name)
        if m is not None:
            out.append(m)
    return out


def set_active(matter_id: str) -> None:
    if not paths.matter_db_path(matter_id).exists():
        raise ValueError(f"matter not found: {matter_id}")
    state = paths.state_path()
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(f'active_matter = "{matter_id}"\n', encoding="utf-8")


def get_active() -> Matter | None:
    state = paths.state_path()
    if not state.exists():
        return None
    data = tomllib.loads(state.read_text(encoding="utf-8"))
    matter_id = data.get("active_matter")
    if not matter_id:
        return None
    return get(matter_id)
