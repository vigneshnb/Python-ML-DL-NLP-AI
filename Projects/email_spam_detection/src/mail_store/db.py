# Webapp mailbox store (SQLite)
#
# The guide's Stage 10 note: "when you build the webapp later, swap this
# [CSV quarantine] for a database table the dashboard reads from".
# This module is that table. Every email that passes through /predict
# lands here, in one of two folders:
#   inbox -> classified HAM (or released from quarantine)
#   spam  -> classified SPAM (quarantined, held for review, never deleted)
#
# sqlite3 ships with Python, so no new dependency is needed.

import csv
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

DB_DIR = "data/mailbox"
DB_PATH = os.path.join(DB_DIR, "mailbox.db")
QUARANTINE_CSV = "data/quarantine/quarantine.csv"

FOLDERS = ("inbox", "spam")


@contextmanager
def _connect():
    os.makedirs(DB_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS emails (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                received_at  TEXT    NOT NULL,
                sender       TEXT    NOT NULL DEFAULT '',
                subject      TEXT    NOT NULL DEFAULT '',
                body         TEXT    NOT NULL,
                label        TEXT    NOT NULL,          -- model prediction: ham / spam
                confidence   REAL,                      -- model probability of that label
                folder       TEXT    NOT NULL,          -- inbox / spam
                is_read      INTEGER NOT NULL DEFAULT 0,
                feedback     TEXT,                      -- 'released' (false positive) / 'reported' (missed spam)
                updated_at   TEXT
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS ix_emails_folder ON emails(folder, received_at)")
    _import_legacy_quarantine()


def _import_legacy_quarantine():
    """One-time import of spam already logged to the Stage 10 CSV, so the
    quarantine folder isn't empty the first time the webapp starts."""
    if not os.path.exists(QUARANTINE_CSV):
        return
    with _connect() as conn:
        if conn.execute("SELECT COUNT(*) FROM emails").fetchone()[0] > 0:
            return
        with open(QUARANTINE_CSV, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                body = (row.get("email_text") or "").strip()
                if not body:
                    continue
                conn.execute(
                    "INSERT INTO emails (received_at, sender, subject, body, label, folder)"
                    " VALUES (?, ?, ?, ?, ?, 'spam')",
                    (row.get("timestamp") or _now(), "", make_subject(body), body,
                     row.get("label") or "spam"),
                )


def _now():
    return datetime.now().isoformat(timespec="seconds")


def make_subject(body, words=8):
    parts = body.split()
    subject = " ".join(parts[:words])
    return subject + ("…" if len(parts) > words else "")


def add_email(body, label, confidence=None, sender="", subject=""):
    folder = "spam" if label == "spam" else "inbox"
    subject = subject.strip() or make_subject(body)
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO emails (received_at, sender, subject, body, label, confidence, folder)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (_now(), sender.strip(), subject, body, label, confidence, folder),
        )
        return cur.lastrowid, folder


def list_emails(folder, q="", limit=50, offset=0):
    where = "folder = ?"
    params = [folder]
    if q:
        where += " AND (body LIKE ? OR subject LIKE ? OR sender LIKE ?)"
        like = f"%{q}%"
        params += [like, like, like]
    with _connect() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM emails WHERE {where}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM emails WHERE {where} ORDER BY received_at DESC, id DESC LIMIT ? OFFSET ?",
            params + [limit, offset],
        ).fetchall()
    return total, [dict(r) for r in rows]


def get_email(email_id, mark_read=True):
    with _connect() as conn:
        row = conn.execute("SELECT * FROM emails WHERE id = ?", (email_id,)).fetchone()
        if row and mark_read and not row["is_read"]:
            conn.execute("UPDATE emails SET is_read = 1 WHERE id = ?", (email_id,))
    return dict(row) if row else None


def move_email(email_id, folder, feedback):
    """Move between folders. Nothing is ever deleted; the user's correction
    is kept in `feedback` so it can feed a future retrain (Stage 11)."""
    with _connect() as conn:
        cur = conn.execute(
            "UPDATE emails SET folder = ?, feedback = ?, updated_at = ? WHERE id = ?",
            (folder, feedback, _now(), email_id),
        )
        return cur.rowcount > 0


def stats(days=7):
    with _connect() as conn:
        counts = {f: 0 for f in FOLDERS}
        for r in conn.execute("SELECT folder, COUNT(*) n FROM emails GROUP BY folder"):
            counts[r["folder"]] = r["n"]
        unread = {f: 0 for f in FOLDERS}
        for r in conn.execute("SELECT folder, COUNT(*) n FROM emails WHERE is_read = 0 GROUP BY folder"):
            unread[r["folder"]] = r["n"]
        released = conn.execute("SELECT COUNT(*) FROM emails WHERE feedback = 'released'").fetchone()[0]
        reported = conn.execute("SELECT COUNT(*) FROM emails WHERE feedback = 'reported'").fetchone()[0]
        daily = [
            dict(r)
            for r in conn.execute(
                """
                SELECT substr(received_at, 1, 10) AS day,
                       SUM(label = 'ham')  AS ham,
                       SUM(label = 'spam') AS spam
                FROM emails
                GROUP BY day ORDER BY day DESC LIMIT ?
                """,
                (days,),
            )
        ][::-1]
    total = counts["inbox"] + counts["spam"]
    return {
        "total": total,
        "inbox": counts["inbox"],
        "spam": counts["spam"],
        "unread": unread,
        "spam_rate": round(counts["spam"] / total, 4) if total else 0.0,
        "released": released,
        "reported": reported,
        "daily": daily,
    }
