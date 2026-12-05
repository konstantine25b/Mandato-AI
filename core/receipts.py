"""Hash-chained, signed audit log. Every decision and money movement is appended.

Changing or removing an earlier entry breaks the chain. Cutting entries off the
end is only detectable against a hash held elsewhere, which is why each payment
answer carries the current ``receipt_hash``.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

import jwt

from common.crypto import SigningKey, canonical_json, sha256_hex, verify_jws

from .db import Database

GENESIS = "0" * 64


class ReceiptLog:
    def __init__(self, db: Database, key: SigningKey) -> None:
        self.db, self.key = db, key
        self.listeners: list = []  # called after each entry, e.g. to notify the person

    @staticmethod
    def _digest(seq: int, ts: float, kind: str, subject: str, payload_json: str, prev: str) -> str:
        return sha256_hex(canonical_json([seq, ts, kind, subject, payload_json, prev]))

    def append(self, kind: str, subject: str, payload: dict[str, Any]) -> str:
        with self.db._lock:  # sequence number and previous hash must be read atomically
            last = self.db.one("SELECT seq, hash FROM receipts ORDER BY seq DESC LIMIT 1")
            seq, prev = (last["seq"] + 1, last["hash"]) if last else (1, GENESIS)
            ts = time.time()
            payload_json = canonical_json(payload)
            digest = self._digest(seq, ts, kind, subject, payload_json, prev)
            signature = self.key.sign({"hash": digest}, typ="receipt+jwt")
            self.db.execute(
                "INSERT INTO receipts (seq, ts, type, subject, payload_json, prev_hash, hash, signature)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (seq, ts, kind, subject, payload_json, prev, digest, signature),
            )
        for listener in self.listeners:
            try:
                listener(kind, subject, payload)
            except Exception:  # a broken notification must never break a payment
                logging.getLogger("mandato.receipts").exception("receipt listener failed")
        return digest

    def head(self) -> str:
        last = self.db.one("SELECT hash FROM receipts ORDER BY seq DESC LIMIT 1")
        return last["hash"] if last else GENESIS

    def entries(self, subjects: list[str] | None = None, limit: int = 500) -> list[dict[str, Any]]:
        if subjects is None:
            return self.db.all("SELECT * FROM receipts ORDER BY seq DESC LIMIT ?", (limit,))[::-1]
        marks = ",".join("?" for _ in subjects)
        return self.db.all(f"SELECT * FROM receipts WHERE subject IN ({marks}) ORDER BY seq", tuple(subjects))

    def verify(self) -> dict[str, Any]:
        rows = self.db._conn.execute("SELECT * FROM receipts ORDER BY seq").fetchall()
        prev = GENESIS
        for expected_seq, row in enumerate(rows, start=1):
            problem = None
            if row["seq"] != expected_seq:
                problem = "missing entry"
            elif row["prev_hash"] != prev:
                problem = "broken link"
            elif row["hash"] != self._digest(
                row["seq"], row["ts"], row["type"], row["subject"], row["payload_json"], row["prev_hash"]
            ):
                problem = "content changed"
            else:
                try:
                    if verify_jws(row["signature"], self.key.public_jwk, typ="receipt+jwt")["hash"] != row["hash"]:
                        problem = "signature mismatch"
                    json.loads(row["payload_json"])
                except (jwt.InvalidTokenError, ValueError):
                    problem = "bad signature"
            if problem:
                return {"ok": False, "entries": len(rows), "broken_at": row["seq"], "problem": problem}
            prev = row["hash"]
        return {"ok": True, "entries": len(rows), "head": prev}
