"""SQLite-backed store for synthetic RFP/DDQ drafts.

Writes are idempotent: retrying the same save (same idempotency key, or same
content when no key is given) returns the original draft instead of creating a
duplicate. The database is replica-local; this is a demo system of record,
not a production RFP platform.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS drafts (
    draft_id TEXT PRIMARY KEY,
    idempotency_key TEXT UNIQUE NOT NULL,
    created_at TEXT NOT NULL,
    payload TEXT NOT NULL
)
"""


class DraftNotFoundError(KeyError):
    """Raised when a draft id does not exist."""


class DraftStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as conn:
            conn.execute(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    @staticmethod
    def content_key(payload: dict) -> str:
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def save(self, payload: dict, idempotency_key: str | None = None) -> tuple[dict, bool]:
        """Persist a draft. Returns ``(record, created)``."""
        key = (idempotency_key or "").strip() or self.content_key(payload)
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT draft_id, created_at, payload FROM drafts WHERE idempotency_key = ?", (key,)
            ).fetchone()
            if row:
                return self._record(*row), False
            count = conn.execute("SELECT COUNT(*) FROM drafts").fetchone()[0]
            draft_id = f"DDQ-DRAFT-{count + 1:04d}"
            created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            conn.execute(
                "INSERT INTO drafts (draft_id, idempotency_key, created_at, payload) VALUES (?, ?, ?, ?)",
                (draft_id, key, created_at, json.dumps(payload)),
            )
            return self._record(draft_id, created_at, json.dumps(payload)), True

    def get(self, draft_id: str) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT draft_id, created_at, payload FROM drafts WHERE draft_id = ?", (draft_id.strip().upper(),)
            ).fetchone()
        if not row:
            raise DraftNotFoundError(draft_id)
        return self._record(*row)

    def recent(self, limit: int = 10) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT draft_id, created_at, payload FROM drafts ORDER BY created_at DESC, draft_id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._record(*row) for row in rows]

    @staticmethod
    def _record(draft_id: str, created_at: str, payload: str) -> dict:
        return {
            "draft_id": draft_id,
            "created_at": created_at,
            "status": "draft_saved",
            "system": "Woodgrove RFP workspace (synthetic demo system; nothing is sent to a consultant)",
            **json.loads(payload),
        }
