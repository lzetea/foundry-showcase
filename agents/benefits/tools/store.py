"""Persist synthetic drafts, tickets, review packs, and delivery receipts."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator
from uuid import UUID, uuid4


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _identifier(value: str) -> str:
    try:
        return str(UUID(value))
    except (ValueError, AttributeError, TypeError) as exc:
        raise ValueError("Use the draft/report ID returned by the corresponding tool.") from exc


class DemoStore:
    """SQLite transactions make repeated tool calls safe within a rehearsal."""

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS drafts (
                    id TEXT PRIMARY KEY, payload TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tickets (
                    number INTEGER PRIMARY KEY AUTOINCREMENT,
                    draft_id TEXT NOT NULL UNIQUE REFERENCES drafts(id),
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS reports (
                    id TEXT PRIMARY KEY, digest TEXT NOT NULL UNIQUE,
                    payload TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS deliveries (
                    id TEXT PRIMARY KEY, report_id TEXT NOT NULL REFERENCES reports(id),
                    channel TEXT NOT NULL, payload TEXT NOT NULL,
                    UNIQUE(report_id, channel)
                );
                """
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def draft_ticket(self, ticket: dict) -> dict:
        draft_id, created_at = str(uuid4()), _now()
        payload = {**ticket, "synthetic": True}
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO drafts VALUES (?, ?, ?)",
                (draft_id, _json(payload), created_at),
            )
        return {**payload, "draft_id": draft_id, "created_at": created_at, "status": "draft"}

    def create_ticket(self, draft_id: str) -> dict:
        draft_id = _identifier(draft_id)
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            draft = connection.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
            if draft is None:
                raise ValueError("Draft not found. Draft a ticket before approving its creation.")
            connection.execute(
                "INSERT OR IGNORE INTO tickets (draft_id, created_at) VALUES (?, ?)",
                (draft_id, _now()),
            )
            ticket = connection.execute(
                "SELECT number, created_at FROM tickets WHERE draft_id = ?", (draft_id,)
            ).fetchone()
            if ticket is None:
                raise RuntimeError("Ticket transaction did not return the saved ticket.")
            return {
                **json.loads(draft["payload"]),
                "draft_id": draft_id,
                "ticket_number": f"MOCK-INC-{ticket['number']:06d}",
                "created_at": ticket["created_at"],
                "status": "mock_created",
                "system": "Simulated ServiceNow; no real ticket was opened.",
            }

    def get_ticket(self, ticket_number: str) -> dict:
        prefix = "MOCK-INC-"
        if not isinstance(ticket_number, str) or not re.fullmatch(r"MOCK-INC-[0-9]{6,18}", ticket_number):
            raise ValueError("Expected a MOCK-INC ticket number returned by create_support_ticket.")
        with self._connect() as connection:
            row = connection.execute(
                "SELECT tickets.draft_id, tickets.created_at, drafts.payload FROM tickets "
                "JOIN drafts ON drafts.id = tickets.draft_id WHERE tickets.number = ?",
                (int(ticket_number[len(prefix):]),),
            ).fetchone()
        if row is None:
            raise ValueError("Mock ticket not found.")
        return {
            **json.loads(row["payload"]),
            "draft_id": row["draft_id"],
            "ticket_number": f"MOCK-INC-{int(ticket_number[len(prefix):]):06d}",
            "created_at": row["created_at"],
            "status": "mock_created",
            "system": "Simulated ServiceNow; no real ticket was opened.",
        }

    def save_report(self, report: dict) -> dict:
        payload = {**report, "synthetic": True}
        serialized = _json(payload)
        digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "INSERT OR IGNORE INTO reports VALUES (?, ?, ?, ?)",
                (str(uuid4()), digest, serialized, _now()),
            )
            row = connection.execute("SELECT * FROM reports WHERE digest = ?", (digest,)).fetchone()
            if row is None:
                raise RuntimeError("Report transaction did not return the saved review pack.")
            return self._report(row)

    @staticmethod
    def _report(row: sqlite3.Row) -> dict:
        return {
            **json.loads(row["payload"]),
            "report_id": row["id"],
            "created_at": row["created_at"],
            "status": "ready",
        }

    def get_report(self, report_id: str) -> dict:
        report_id = _identifier(report_id)
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
        if row is None:
            raise ValueError("Review pack not found. Build a pack before attempting delivery.")
        return self._report(row)

    def distribute_report(self, report_id: str, channel: str, recipients: list[dict]) -> dict:
        report = self.get_report(report_id)
        if channel not in {"teams", "outlook"}:
            raise ValueError("Delivery channel must be 'teams' or 'outlook'.")
        if not recipients:
            raise ValueError("The synthetic recipient directory returned no recipients.")
        receipt = {
            "receipt_id": f"MOCK-DELIVERY-{uuid4()}",
            "report_id": report["report_id"],
            "country": report["country"],
            "month": report["month"],
            "channel": channel,
            "recipients": recipients,
            "created_at": _now(),
            "synthetic": True,
            "status": "simulated",
            "delivered": False,
            "notice": "Distribution simulated. No Teams posts or Outlook emails were sent.",
        }
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "INSERT OR IGNORE INTO deliveries VALUES (?, ?, ?, ?)",
                (receipt["receipt_id"], report["report_id"], channel, _json(receipt)),
            )
            row = connection.execute(
                "SELECT payload FROM deliveries WHERE report_id = ? AND channel = ?",
                (report["report_id"], channel),
            ).fetchone()
            if row is None:
                raise RuntimeError("Delivery transaction did not return the saved mock receipt.")
            return json.loads(row["payload"])
