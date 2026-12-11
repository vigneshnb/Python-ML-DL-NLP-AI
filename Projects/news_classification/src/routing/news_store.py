# SQLite store for routed news — the "database table" Stage 9 says to swap the
# CSV feeds for once a news app sits on top. Each row is one classified
# article; its category column decides which feed list it appears in.

import hashlib
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

from src import config

_write_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS news (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    received_at        TEXT NOT NULL,
    published_at       TEXT,
    headline           TEXT NOT NULL,
    body               TEXT NOT NULL,
    source             TEXT NOT NULL,
    url                TEXT,
    content_hash       TEXT NOT NULL UNIQUE,
    category           TEXT NOT NULL,          -- feed it is routed to (may be edited)
    predicted_category TEXT NOT NULL,          -- what the model said
    confidence         REAL NOT NULL,
    score              REAL NOT NULL,
    margin             REAL NOT NULL,
    needs_review       INTEGER NOT NULL DEFAULT 0,
    reviewed           INTEGER NOT NULL DEFAULT 0,
    alternatives       TEXT
);
CREATE INDEX IF NOT EXISTS idx_news_category ON news(category, id DESC);
CREATE INDEX IF NOT EXISTS idx_news_review   ON news(needs_review, reviewed);
"""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def _connect():
    conn = sqlite3.connect(config.DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    os.makedirs(os.path.dirname(config.DB_PATH) or ".", exist_ok=True)
    with _connect() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)


def content_hash(headline, body):
    key = f"{(headline or '').strip().lower()}|{(body or '').strip().lower()[:500]}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()


def exists(headline, body):
    with _connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM news WHERE content_hash = ?", (content_hash(headline, body),)
        ).fetchone()
        return row is not None


def _row(r):
    d = dict(r)
    d["needs_review"] = bool(d["needs_review"])
    d["reviewed"] = bool(d["reviewed"])
    d["alternatives"] = json.loads(d["alternatives"] or "[]")
    d["edited"] = d["category"] != d["predicted_category"]
    return d


def add_article(headline, body, source, url, published_at, result):
    """Insert a classified article. Returns the stored row, or None when the
    same story is already in the store (duplicates are skipped)."""
    with _write_lock, _connect() as conn:
        try:
            cur = conn.execute(
                """INSERT INTO news (received_at, published_at, headline, body, source, url,
                       content_hash, category, predicted_category, confidence, score,
                       margin, needs_review, alternatives)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    _now(), published_at, headline, body, source, url,
                    content_hash(headline, body),
                    result["category"], result["category"],
                    result["confidence"], result["score"], result["margin"],
                    int(result["needs_review"]), json.dumps(result["alternatives"]),
                ),
            )
        except sqlite3.IntegrityError:
            return None
        row = conn.execute("SELECT * FROM news WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _row(row)


def list_articles(category=None, q=None, review=False, since_id=None, limit=50, offset=0):
    where, params = [], []
    if category:
        where.append("category = ?")
        params.append(category)
    if review:
        where.append("needs_review = 1 AND reviewed = 0")
    if since_id:
        where.append("id > ?")
        params.append(int(since_id))
    if q:
        where.append("(headline LIKE ? OR body LIKE ?)")
        params += [f"%{q}%", f"%{q}%"]

    sql = "SELECT * FROM news"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id DESC LIMIT ? OFFSET ?"
    params += [int(limit), int(offset)]

    with _connect() as conn:
        return [_row(r) for r in conn.execute(sql, params).fetchall()]


def get_article(article_id):
    with _connect() as conn:
        r = conn.execute("SELECT * FROM news WHERE id = ?", (article_id,)).fetchone()
        return _row(r) if r else None


def update_category(article_id, category):
    """Editor re-routes an article (or confirms the model's choice)."""
    with _write_lock, _connect() as conn:
        conn.execute(
            "UPDATE news SET category = ?, reviewed = 1 WHERE id = ?", (category, article_id)
        )
    return get_article(article_id)


def delete_article(article_id):
    with _write_lock, _connect() as conn:
        return conn.execute("DELETE FROM news WHERE id = ?", (article_id,)).rowcount > 0


def clear_all():
    with _write_lock, _connect() as conn:
        conn.execute("DELETE FROM news")


def stats():
    with _connect() as conn:
        total = conn.execute("SELECT COUNT(*) FROM news").fetchone()[0]
        by_cat = {
            r["category"]: r["n"]
            for r in conn.execute("SELECT category, COUNT(*) AS n FROM news GROUP BY category")
        }
        review = conn.execute(
            "SELECT COUNT(*) FROM news WHERE needs_review = 1 AND reviewed = 0"
        ).fetchone()[0]
        edited = conn.execute(
            "SELECT COUNT(*) FROM news WHERE category != predicted_category"
        ).fetchone()[0]
        by_source = {
            r["source"]: r["n"]
            for r in conn.execute(
                "SELECT source, COUNT(*) AS n FROM news GROUP BY source ORDER BY n DESC LIMIT 20"
            )
        }
        last_id = conn.execute("SELECT COALESCE(MAX(id), 0) FROM news").fetchone()[0]
    return {
        "total": total,
        "by_category": by_cat,
        "needs_review": review,
        "edited": edited,
        "by_source": by_source,
        "last_id": last_id,
    }
