"""SQLite persistence for normalized jobs and organization-level leads."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from OpportunityEngine.models import Opportunity, utc_now_iso


class OpportunityRepository:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        if str(db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.db_path), timeout=15)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS opportunities (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL CHECK (kind IN ('jobs', 'leads')),
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    snippet TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT '',
                    company TEXT,
                    location TEXT,
                    published_at TEXT,
                    score INTEGER NOT NULL DEFAULT 0,
                    signals_json TEXT NOT NULL DEFAULT '[]',
                    query TEXT NOT NULL DEFAULT '',
                    discovered_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(kind, url)
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_opportunities_kind_updated "
                "ON opportunities(kind, updated_at DESC)"
            )

    @staticmethod
    def _record_id(kind: str, url: str) -> str:
        return hashlib.sha256(f"{kind}|{url}".encode("utf-8")).hexdigest()

    def save_many(self, records: list[Opportunity]) -> list[dict[str, Any]]:
        now = utc_now_iso()
        with self._connect() as connection:
            for item in records:
                connection.execute(
                    """
                    INSERT INTO opportunities (
                        id, kind, title, url, snippet, source, company, location,
                        published_at, score, signals_json, query, discovered_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(kind, url) DO UPDATE SET
                        title=excluded.title,
                        snippet=excluded.snippet,
                        source=excluded.source,
                        company=excluded.company,
                        location=excluded.location,
                        published_at=excluded.published_at,
                        score=excluded.score,
                        signals_json=excluded.signals_json,
                        query=excluded.query,
                        updated_at=excluded.updated_at
                    """,
                    (
                        self._record_id(item.kind, item.url), item.kind, item.title,
                        item.url, item.snippet, item.source, item.company,
                        item.location, item.published_at, item.score,
                        json.dumps(item.signals, ensure_ascii=False), item.query,
                        item.discovered_at, now,
                    ),
                )
            connection.commit()
        return self.list_recent(kind=records[0].kind if records else None, limit=max(len(records), 1))

    def list_recent(self, kind: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 100))
        sql = "SELECT * FROM opportunities"
        params: list[Any] = []
        if kind:
            sql += " WHERE kind = ?"
            params.append(kind)
        sql += " ORDER BY updated_at DESC LIMIT ?"
        params.append(limit)
        with self._connect() as connection:
            rows = connection.execute(sql, params).fetchall()
        output: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["signals"] = json.loads(item.pop("signals_json") or "[]")
            output.append(item)
        return output
