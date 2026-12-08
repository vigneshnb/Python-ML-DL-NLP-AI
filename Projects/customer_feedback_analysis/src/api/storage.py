"""SQLite storage for collected feedback (stdlib only)."""
import sqlite3
from contextlib import contextmanager
from datetime import datetime

from src.utils.config import PROJECT_ROOT

DB_PATH = PROJECT_ROOT / "data" / "feedback.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS feedback (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at    TEXT    NOT NULL,
    customer_name TEXT,
    email         TEXT,
    product       TEXT,
    rating        INTEGER,
    review        TEXT    NOT NULL,
    sentiment     TEXT    NOT NULL,
    confidence    REAL,
    alert_status  TEXT    NOT NULL DEFAULT 'not_needed',
    alert_error   TEXT
);
"""


@contextmanager
def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with connect() as c:
        c.executescript(SCHEMA)


def insert_feedback(*, customer_name, email, product, rating, review, sentiment,
                    confidence, alert_status) -> int:
    with connect() as c:
        cur = c.execute(
            """INSERT INTO feedback (created_at, customer_name, email, product, rating,
                                     review, sentiment, confidence, alert_status)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (datetime.now().isoformat(timespec="seconds"), customer_name, email, product,
             rating, review, sentiment, confidence, alert_status),
        )
        return cur.lastrowid


def set_alert_status(feedback_id: int, status: str, error: str | None = None):
    with connect() as c:
        c.execute("UPDATE feedback SET alert_status=?, alert_error=? WHERE id=?",
                  (status, error, feedback_id))


def get_feedback(feedback_id: int) -> dict | None:
    with connect() as c:
        row = c.execute("SELECT * FROM feedback WHERE id=?", (feedback_id,)).fetchone()
        return dict(row) if row else None


def list_feedback(limit: int = 50, sentiment: str | None = None) -> list[dict]:
    q, args = "SELECT * FROM feedback", []
    if sentiment:
        q += " WHERE sentiment=?"
        args.append(sentiment)
    q += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    with connect() as c:
        return [dict(r) for r in c.execute(q, args).fetchall()]


def stats() -> dict:
    with connect() as c:
        rows = c.execute("SELECT sentiment, COUNT(*) n FROM feedback GROUP BY sentiment").fetchall()
        alerts = c.execute("SELECT COUNT(*) FROM feedback WHERE alert_status='sent'").fetchone()[0]
    counts = {"positive": 0, "neutral": 0, "negative": 0}
    for r in rows:
        counts[r["sentiment"]] = r["n"]
    return {"total": sum(counts.values()), **counts, "alerts_sent": alerts}
