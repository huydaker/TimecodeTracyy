from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from pathlib import Path
from typing import Any


class AuditStore:
    """Append-only audit logging.

    Active show state intentionally remains in memory. After a server restart,
    clients must reconnect and prepare/arm again instead of automatically
    restoring an old safety-critical run.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self._write_lock = asyncio.Lock()

    async def initialize(self) -> None:
        await asyncio.to_thread(self._initialize_sync)

    def _initialize_sync(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_unix_ms INTEGER NOT NULL,
                    show_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    device_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    sequence INTEGER,
                    payload_json TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_audit_show_time
                ON audit_events(show_id, created_unix_ms)
                """
            )
            connection.commit()

    async def append(
        self,
        *,
        show_id: str,
        role: str,
        device_id: str,
        event_type: str,
        sequence: int | None,
        payload: dict[str, Any],
    ) -> None:
        record = (
            int(time.time() * 1000),
            show_id,
            role,
            device_id,
            event_type,
            sequence,
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        )
        async with self._write_lock:
            await asyncio.to_thread(self._append_sync, record)

    def _append_sync(self, record: tuple[Any, ...]) -> None:
        with sqlite3.connect(self.path) as connection:
            connection.execute(
                """
                INSERT INTO audit_events (
                    created_unix_ms,
                    show_id,
                    role,
                    device_id,
                    event_type,
                    sequence,
                    payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                record,
            )
            connection.commit()

    async def recent(self, show_id: str, limit: int = 100) -> list[dict[str, Any]]:
        safe_limit = max(1, min(1000, int(limit)))
        return await asyncio.to_thread(self._recent_sync, show_id, safe_limit)

    def _recent_sync(self, show_id: str, limit: int) -> list[dict[str, Any]]:
        with sqlite3.connect(self.path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT created_unix_ms, show_id, role, device_id,
                       event_type, sequence, payload_json
                FROM audit_events
                WHERE show_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (show_id, limit),
            ).fetchall()
        result: list[dict[str, Any]] = []
        for row in reversed(rows):
            result.append(
                {
                    "created_unix_ms": row["created_unix_ms"],
                    "show_id": row["show_id"],
                    "role": row["role"],
                    "device_id": row["device_id"],
                    "event_type": row["event_type"],
                    "sequence": row["sequence"],
                    "payload": json.loads(row["payload_json"]),
                }
            )
        return result
