"""SQLite persistence with durable offer identity and notification deduplication."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=FULL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS offers (
            offer_id TEXT PRIMARY KEY,
            appid INTEGER NOT NULL,
            title TEXT NOT NULL,
            first_detected TEXT NOT NULL,
            last_detected TEXT NOT NULL,
            original_price INTEGER,
            current_price INTEGER,
            discount_percent INTEGER,
            classification TEXT NOT NULL,
            expires_at TEXT,
            notified INTEGER NOT NULL DEFAULT 0,
            last_notified TEXT
        );
        CREATE INDEX IF NOT EXISTS offers_appid_idx ON offers(appid);
        PRAGMA user_version=1;
        """)
        self.conn.commit()

    def record(self, offer: dict[str, Any]) -> tuple[str, bool]:
        """Upsert an observation. Returns offer ID and whether it needs announcing."""
        appid = int(offer["appid"])
        initial = offer.get("original_price")
        discount = int(offer.get("discount_percent") or 100)
        # A change from prior positive list price or expiry marks a new promo period.
        identity = f"{appid}:{initial if initial is not None else 'unknown'}:{offer.get('expires_at') or 'no-expiry'}"
        stamp = now_iso()
        row = self.conn.execute("SELECT notified FROM offers WHERE offer_id=?", (identity,)).fetchone()
        is_new = row is None or not row["notified"]
        self.conn.execute("""INSERT INTO offers
            (offer_id,appid,title,first_detected,last_detected,original_price,current_price,
             discount_percent,classification,expires_at,notified)
            VALUES (?,?,?,?,?,?,?,?,?,?,0)
            ON CONFLICT(offer_id) DO UPDATE SET title=excluded.title,last_detected=excluded.last_detected,
            original_price=excluded.original_price,current_price=excluded.current_price,
            discount_percent=excluded.discount_percent,classification=excluded.classification""",
            (identity, appid, offer.get("title", "Unknown title"), stamp, stamp, initial,
             offer.get("current_price", 0), discount, offer.get("classification", "UNKNOWN"), offer.get("expires_at")))
        self.conn.commit()
        return identity, is_new

    def mark_notified(self, offer_id: str) -> None:
        self.conn.execute("UPDATE offers SET notified=1,last_notified=? WHERE offer_id=?", (now_iso(), offer_id))
        self.conn.commit()

    def status(self) -> dict[str, int]:
        rows = self.conn.execute("SELECT classification, COUNT(*) n FROM offers GROUP BY classification").fetchall()
        result = {r["classification"]: r["n"] for r in rows}
        result["TOTAL"] = sum(result.values())
        result["ANNOUNCED"] = self.conn.execute("SELECT COUNT(*) FROM offers WHERE notified=1").fetchone()[0]
        return result

    def close(self) -> None:
        self.conn.close()
