"""SQLite-backed storage for content status and the structured audit log.

Two tables:
  * content   -- current state of each submission (status can change on appeal)
  * audit_log -- append-only record of every decision and appeal event

The audit log is the canonical record graders rely on, so it is append-only:
we never mutate a past entry, we add a new one.
"""

import json
import sqlite3
from contextlib import contextmanager

from config import DB_PATH


@contextmanager
def _connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    """Create tables if they do not exist. Safe to call on every startup."""
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS content (
                content_id   TEXT PRIMARY KEY,
                creator_id   TEXT NOT NULL,
                text         TEXT NOT NULL,
                attribution  TEXT NOT NULL,
                confidence   REAL NOT NULL,
                llm_score    REAL NOT NULL,
                style_score  REAL NOT NULL,
                status       TEXT NOT NULL,
                created_at   TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_log (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type   TEXT NOT NULL,          -- classification | appeal
                content_id   TEXT NOT NULL,
                creator_id   TEXT,
                timestamp    TEXT NOT NULL,
                attribution  TEXT,
                confidence   REAL,
                llm_score    REAL,
                style_score  REAL,
                status       TEXT,
                appeal_reasoning TEXT,
                details      TEXT                    -- JSON blob for extras
            )
            """
        )


def save_content(record: dict):
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO content
                (content_id, creator_id, text, attribution, confidence,
                 llm_score, style_score, status, created_at)
            VALUES (:content_id, :creator_id, :text, :attribution, :confidence,
                    :llm_score, :style_score, :status, :created_at)
            """,
            record,
        )


def get_content(content_id: str):
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM content WHERE content_id = ?", (content_id,)
        ).fetchone()
        return dict(row) if row else None


def update_status(content_id: str, status: str) -> bool:
    with _connect() as conn:
        cur = conn.execute(
            "UPDATE content SET status = ? WHERE content_id = ?",
            (status, content_id),
        )
        return cur.rowcount > 0


def add_audit_entry(entry: dict):
    """Append one structured entry to the audit log."""
    payload = {
        "event_type": entry.get("event_type"),
        "content_id": entry.get("content_id"),
        "creator_id": entry.get("creator_id"),
        "timestamp": entry.get("timestamp"),
        "attribution": entry.get("attribution"),
        "confidence": entry.get("confidence"),
        "llm_score": entry.get("llm_score"),
        "style_score": entry.get("style_score"),
        "status": entry.get("status"),
        "appeal_reasoning": entry.get("appeal_reasoning"),
        "details": json.dumps(entry.get("details")) if entry.get("details") else None,
    }
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO audit_log
                (event_type, content_id, creator_id, timestamp, attribution,
                 confidence, llm_score, style_score, status, appeal_reasoning, details)
            VALUES (:event_type, :content_id, :creator_id, :timestamp, :attribution,
                    :confidence, :llm_score, :style_score, :status,
                    :appeal_reasoning, :details)
            """,
            payload,
        )


def get_log(limit: int = 50):
    """Return the most recent audit entries, newest first."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    entries = []
    for row in rows:
        entry = dict(row)
        if entry.get("details"):
            try:
                entry["details"] = json.loads(entry["details"])
            except (TypeError, ValueError):
                pass
        entries.append(entry)
    return entries
