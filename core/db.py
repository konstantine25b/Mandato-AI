"""SQLite storage. One process, one connection; JSON columns are encoded here."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS mandates (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL, status TEXT NOT NULL, user_text TEXT NOT NULL,
  constraints_json TEXT NOT NULL, instruments_json TEXT NOT NULL DEFAULT '[]',
  open_payment_jwt TEXT, open_checkout_jwt TEXT, summary_json TEXT NOT NULL DEFAULT '{}',
  created_at REAL NOT NULL, signed_at REAL
);
CREATE TABLE IF NOT EXISTS proposals (
  id TEXT PRIMARY KEY, mandate_id TEXT NOT NULL, user_id TEXT NOT NULL, merchant_id TEXT NOT NULL,
  checkout_hash TEXT NOT NULL, cart_key TEXT NOT NULL, checkout_jwt TEXT NOT NULL,
  checkout_json TEXT NOT NULL, total_minor INTEGER NOT NULL, instrument_id TEXT NOT NULL,
  decision TEXT, decided_by TEXT NOT NULL DEFAULT '', score REAL, stakes TEXT, status TEXT NOT NULL,
  reasons_json TEXT NOT NULL DEFAULT '[]', signals_json TEXT NOT NULL DEFAULT '{}',
  auditor_json TEXT NOT NULL DEFAULT '{}', alternatives_json TEXT NOT NULL DEFAULT '[]',
  trace_json TEXT NOT NULL DEFAULT '{}', justification TEXT NOT NULL DEFAULT '',
  rail_payment_id TEXT, order_id TEXT, result_code TEXT, refunded_minor INTEGER NOT NULL DEFAULT 0,
  asked INTEGER NOT NULL DEFAULT 0, approval_expires_at REAL, approval_resolved_at REAL,
  note TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS proposals_by_mandate ON proposals(mandate_id, created_at);
CREATE TABLE IF NOT EXISTS history (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, merchant_id TEXT NOT NULL,
  product_type TEXT NOT NULL, category TEXT NOT NULL, amount_minor INTEGER NOT NULL,
  ts REAL NOT NULL, proposal_id TEXT, seeded INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, merchant_id TEXT NOT NULL,
  kind TEXT NOT NULL, ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS merchants (id TEXT PRIMARY KEY, name TEXT NOT NULL, public_jwk_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS receipts (
  seq INTEGER PRIMARY KEY, ts REAL NOT NULL, type TEXT NOT NULL, subject TEXT NOT NULL,
  payload_json TEXT NOT NULL, prev_hash TEXT NOT NULL, hash TEXT NOT NULL, signature TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, kind TEXT NOT NULL, tone TEXT NOT NULL,
  proposal_id TEXT NOT NULL, mandate_id TEXT NOT NULL, text TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0
);
"""

_JSON_SUFFIX = "_json"


class Database:
    def __init__(self, path: Path | str) -> None:
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(SCHEMA)

    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, params)

    @staticmethod
    def _decode(row: sqlite3.Row) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key in row.keys():
            if key.endswith(_JSON_SUFFIX):
                out[key[: -len(_JSON_SUFFIX)]] = json.loads(row[key])
            else:
                out[key] = row[key]
        return out

    def all(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [self._decode(r) for r in self._conn.execute(sql, params).fetchall()]

    def one(self, sql: str, params: tuple = ()) -> dict[str, Any] | None:
        rows = self.all(sql, params)
        return rows[0] if rows else None

    @staticmethod
    def _encode(values: dict[str, Any]) -> dict[str, Any]:
        out = {}
        for key, value in values.items():
            if isinstance(value, (dict, list)):
                out[key + _JSON_SUFFIX] = json.dumps(value, ensure_ascii=False)
            else:
                out[key] = value
        return out

    def insert(self, table: str, **values: Any) -> None:
        row = self._encode(values)
        columns = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        self.execute(f"INSERT INTO {table} ({columns}) VALUES ({marks})", tuple(row.values()))

    def update(self, table: str, row_id: str, **values: Any) -> None:
        if table == "proposals":
            values.setdefault("updated_at", time.time())
        row = self._encode(values)
        assignments = ", ".join(f"{c} = ?" for c in row)
        self.execute(f"UPDATE {table} SET {assignments} WHERE id = ?", (*row.values(), row_id))

    def setting(self, key: str, default: Any = None) -> Any:
        row = self.one("SELECT value FROM settings WHERE key = ?", (key,))
        return default if row is None else json.loads(row["value"])

    def set_setting(self, key: str, value: Any) -> None:
        self.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, json.dumps(value)),
        )

    def wipe(self) -> None:
        for table in ("mandates", "proposals", "history", "feedback", "merchants", "receipts", "settings",
                      "notifications"):
            self.execute(f"DELETE FROM {table}")
