import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


def _database_path():
    data_dir = Path(os.getenv("DATA_DIR", Path(__file__).with_name("data")))
    return data_dir / "blog_state.sqlite3"


@contextmanager
def _connect():
    database_path = _database_path()
    database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database_path, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA foreign_keys=ON")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_store():
    with _connect() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS runs (
                slot_id TEXT PRIMARY KEY,
                scheduled_for TEXT NOT NULL,
                started_at TEXT NOT NULL,
                completed_at TEXT,
                status TEXT NOT NULL,
                topic TEXT,
                title TEXT,
                post_url TEXT,
                message TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS topics (
                topic_key TEXT PRIMARY KEY,
                topic TEXT NOT NULL,
                slot_id TEXT NOT NULL,
                status TEXT NOT NULL,
                post_url TEXT,
                published_at TEXT,
                FOREIGN KEY(slot_id) REFERENCES runs(slot_id)
            );
            CREATE TABLE IF NOT EXISTS agent_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS agent_notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                note TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS agent_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS runs_scheduled_for_idx
                ON runs(scheduled_for DESC);
            CREATE INDEX IF NOT EXISTS agent_messages_session_idx
                ON agent_messages(session_id, id DESC);
            """
        )


def get_agent_settings(default_slots):
    initialize_store()
    with _connect() as connection:
        rows = connection.execute(
            "SELECT key, value FROM agent_settings"
        ).fetchall()
    values = {row["key"]: row["value"] for row in rows}
    try:
        daily_target = int(values.get("daily_target", "3"))
    except ValueError:
        daily_target = 3
    if not 1 <= daily_target <= 3:
        daily_target = 3
    slots = values.get("posting_slots", ",".join(default_slots)).split(",")
    return {
        "daily_target": daily_target,
        "posting_slots": tuple(slot for slot in slots if slot),
    }


def update_agent_settings(*, daily_target=None, posting_slots=None):
    initialize_store()
    if daily_target is not None and not 1 <= daily_target <= 3:
        raise ValueError("Daily target must be between 1 and 3.")
    if posting_slots is not None and len(posting_slots) != 3:
        raise ValueError("Exactly three posting times are required.")

    updated_at = datetime.now(timezone.utc).isoformat()
    with _connect() as connection:
        if daily_target is not None:
            connection.execute(
                """
                INSERT INTO agent_settings(key, value, updated_at) VALUES('daily_target', ?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                """,
                (str(daily_target), updated_at),
            )
        if posting_slots is not None:
            connection.execute(
                """
                INSERT INTO agent_settings(key, value, updated_at) VALUES('posting_slots', ?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                """,
                (",".join(posting_slots), updated_at),
            )


def save_agent_note(note):
    initialize_store()
    with _connect() as connection:
        cursor = connection.execute(
            "INSERT INTO agent_notes(created_at, note) VALUES(?, ?)",
            (datetime.now(timezone.utc).isoformat(), note),
        )
        return cursor.lastrowid


def get_agent_notes(limit=10):
    initialize_store()
    with _connect() as connection:
        rows = connection.execute(
            "SELECT created_at, note FROM agent_notes ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def save_agent_message(session_id, role, content):
    initialize_store()
    if role not in {"user", "assistant"}:
        raise ValueError("Unsupported agent message role.")
    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO agent_messages(session_id, role, content, created_at)
            VALUES(?, ?, ?, ?)
            """,
            (session_id, role, content, datetime.now(timezone.utc).isoformat()),
        )
        connection.execute(
            """
            DELETE FROM agent_messages
            WHERE session_id = ? AND id NOT IN (
                SELECT id FROM agent_messages
                WHERE session_id = ? ORDER BY id DESC LIMIT 40
            )
            """,
            (session_id, session_id),
        )


def get_agent_messages(session_id, limit=20):
    initialize_store()
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT role, content, created_at FROM (
                SELECT role, content, created_at, id
                FROM agent_messages WHERE session_id = ?
                ORDER BY id DESC LIMIT ?
            ) ORDER BY id
            """,
            (session_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def claim_run(slot_id, scheduled_for):
    initialize_store()
    with _connect() as connection:
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO runs
                (slot_id, scheduled_for, started_at, status, message)
            VALUES (?, ?, ?, 'running', 'Starting scheduled run')
            """,
            (slot_id, scheduled_for, datetime.now(timezone.utc).isoformat()),
        )
        return cursor.rowcount == 1


def update_run(
    slot_id,
    *,
    status,
    message,
    topic=None,
    title=None,
    post_url=None,
):
    initialize_store()
    completed_at = (
        datetime.now(timezone.utc).isoformat()
        if status in {"published", "failed", "uncertain", "skipped"}
        else None
    )
    with _connect() as connection:
        connection.execute(
            """
            UPDATE runs
            SET status = ?,
                message = ?,
                topic = COALESCE(?, topic),
                title = COALESCE(?, title),
                post_url = COALESCE(?, post_url),
                completed_at = COALESCE(?, completed_at)
            WHERE slot_id = ?
            """,
            (status, message, topic, title, post_url, completed_at, slot_id),
        )


def is_topic_reserved(topic_key):
    initialize_store()
    with _connect() as connection:
        return connection.execute(
            "SELECT 1 FROM topics WHERE topic_key = ?", (topic_key,)
        ).fetchone() is not None


def reserve_topic(
    topic_key,
    topic,
    slot_id,
    daily_target=3,
    live_published_today=0,
):
    initialize_store()
    with _connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        daily_counts = connection.execute(
            """
            SELECT
                SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending,
                SUM(CASE WHEN status = 'published' THEN 1 ELSE 0 END) AS published
            FROM topics
            WHERE substr(slot_id, 1, 10) = ?
              AND status IN ('pending', 'published')
            """,
            (slot_id[:10],),
        ).fetchone()
        pending_count = daily_counts["pending"] or 0
        published_count = daily_counts["published"] or 0
        quota_used = pending_count + max(published_count, live_published_today)
        if quota_used >= daily_target:
            return False
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO topics (topic_key, topic, slot_id, status)
            VALUES (?, ?, ?, 'pending')
            """,
            (topic_key, topic, slot_id),
        )
        return cursor.rowcount == 1


def finish_published_run(slot_id, topic_key, topic, title, post_url):
    initialize_store()
    published_at = datetime.now(timezone.utc).isoformat()
    with _connect() as connection:
        connection.execute(
            """
            UPDATE topics
            SET status = 'published', post_url = ?, published_at = ?
            WHERE topic_key = ? AND slot_id = ?
            """,
            (post_url, published_at, topic_key, slot_id),
        )
        connection.execute(
            """
            UPDATE runs
            SET status = 'published', topic = ?, title = ?, post_url = ?,
                message = 'Published successfully', completed_at = ?
            WHERE slot_id = ?
            """,
            (topic, title, post_url, published_at, slot_id),
        )


def dashboard_snapshot(today, slot_ids):
    initialize_store()
    with _connect() as connection:
        published_today = connection.execute(
            """
            SELECT COUNT(*) AS count FROM runs
            WHERE status = 'published' AND substr(scheduled_for, 1, 10) = ?
            """,
            (today,),
        ).fetchone()["count"]
        published_total = connection.execute(
            "SELECT COUNT(*) AS count FROM topics WHERE status = 'published'"
        ).fetchone()["count"]
        runs = connection.execute(
            """
            SELECT slot_id, scheduled_for, started_at, completed_at, status,
                   topic, title, post_url, message
            FROM runs ORDER BY scheduled_for DESC LIMIT 20
            """
        ).fetchall()
        agent_runs = connection.execute(
            """
            SELECT slot_id, scheduled_for, started_at, completed_at, status,
                   topic, title, post_url, message
            FROM runs ORDER BY started_at DESC LIMIT 1000
            """
        ).fetchall()
        run_by_slot = {row["slot_id"]: dict(row) for row in runs}

    return {
        "published_today": published_today,
        "daily_target": len(slot_ids),
        "published_total": published_total,
        "runs": [dict(row) for row in runs],
        "agent_runs": [dict(row) for row in agent_runs],
        "today_slots": [run_by_slot.get(slot_id) for slot_id in slot_ids],
    }
