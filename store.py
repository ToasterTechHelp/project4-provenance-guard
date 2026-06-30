"""SQLite storage: one DB, two tables.

  submissions  -> current state of each piece of content; `status` is mutable
                  (classified -> under_review) so appeals can update it.
  audit_log    -> append-only event history (submit, appeal). Never overwritten,
                  so GET /log shows the full story including appeals next to the
                  original decision.

See planning.md "Architecture" for why these are split.
"""

import json
import sqlite3
import uuid
from datetime import datetime, timezone

from config import DB_PATH


def _conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with _conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS submissions (
                content_id   TEXT PRIMARY KEY,
                creator_id   TEXT,
                text         TEXT,
                attribution  TEXT,
                confidence   REAL,
                llm_score    REAL,
                style_score  REAL,
                status       TEXT,
                created_at   TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_log (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                event        TEXT,        -- "submit" | "appeal"
                content_id   TEXT,
                creator_id   TEXT,
                timestamp    TEXT,
                attribution  TEXT,
                confidence   REAL,
                llm_score    REAL,
                style_score  REAL,
                status       TEXT,
                appeal_reasoning TEXT
            )
            """
        )


def _now():
    return datetime.now(timezone.utc).isoformat()


def create_submission(creator_id, text, attribution, confidence, llm_score, style_score):
    """Insert a new submission (status=classified) and return its content_id."""
    content_id = str(uuid.uuid4())
    ts = _now()
    with _conn() as conn:
        conn.execute(
            """INSERT INTO submissions
               (content_id, creator_id, text, attribution, confidence,
                llm_score, style_score, status, created_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (content_id, creator_id, text, attribution, confidence,
             llm_score, style_score, "classified", ts),
        )
        conn.execute(
            """INSERT INTO audit_log
               (event, content_id, creator_id, timestamp, attribution,
                confidence, llm_score, style_score, status, appeal_reasoning)
               VALUES ('submit',?,?,?,?,?,?,?,?,NULL)""",
            (content_id, creator_id, ts, attribution, confidence,
             llm_score, style_score, "classified"),
        )
    return content_id


def get_submission(content_id):
    with _conn() as conn:
        row = conn.execute(
            "SELECT * FROM submissions WHERE content_id = ?", (content_id,)
        ).fetchone()
    return dict(row) if row else None


def set_status(content_id, status):
    with _conn() as conn:
        conn.execute(
            "UPDATE submissions SET status = ? WHERE content_id = ?",
            (status, content_id),
        )


def append_appeal(content_id, creator_reasoning):
    """Log an appeal event next to the original decision (does not overwrite it)."""
    sub = get_submission(content_id)
    with _conn() as conn:
        conn.execute(
            """INSERT INTO audit_log
               (event, content_id, creator_id, timestamp, attribution,
                confidence, llm_score, style_score, status, appeal_reasoning)
               VALUES ('appeal',?,?,?,?,?,?,?,?,?)""",
            (content_id,
             sub["creator_id"] if sub else None,
             _now(),
             sub["attribution"] if sub else None,
             sub["confidence"] if sub else None,
             sub["llm_score"] if sub else None,
             sub["style_score"] if sub else None,
             "under_review",
             creator_reasoning),
        )


def recent_log(limit=50):
    """Most recent audit-log entries, newest first, as a list of dicts."""
    with _conn() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]
