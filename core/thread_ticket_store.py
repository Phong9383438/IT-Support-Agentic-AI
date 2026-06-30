"""SQLite mapping: conversation thread_id -> active Jira issue key."""

from __future__ import annotations

import os
import sqlite3
import threading
from typing import Optional

_lock = threading.Lock()


def _db_path() -> str:
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    data_dir = os.path.join(base_dir, "data")
    os.makedirs(data_dir, exist_ok=True)
    return os.path.join(data_dir, "itsm_memory.db")


def init_schema() -> None:
    with _lock:
        conn = sqlite3.connect(_db_path(), check_same_thread=False)
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS thread_active_ticket (
                    thread_id TEXT PRIMARY KEY,
                    jira_key TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
                )
                """
            )
            conn.commit()
        finally:
            conn.close()


def get_active_ticket(thread_id: str) -> Optional[str]:
    if not (thread_id or "").strip():
        return None
    init_schema()
    with _lock:
        conn = sqlite3.connect(_db_path(), check_same_thread=False)
        try:
            row = conn.execute(
                "SELECT jira_key FROM thread_active_ticket WHERE thread_id = ?",
                (thread_id.strip(),),
            ).fetchone()
            return str(row[0]).strip() if row and row[0] else None
        finally:
            conn.close()


def set_active_ticket(thread_id: str, jira_key: str) -> None:
    tid = (thread_id or "").strip()
    key = (jira_key or "").strip()
    if not tid or not key:
        return
    init_schema()
    with _lock:
        conn = sqlite3.connect(_db_path(), check_same_thread=False)
        try:
            conn.execute(
                """
                INSERT INTO thread_active_ticket (thread_id, jira_key, updated_at)
                VALUES (?, ?, datetime('now'))
                ON CONFLICT(thread_id) DO UPDATE SET
                    jira_key = excluded.jira_key,
                    updated_at = excluded.updated_at
                """,
                (tid, key),
            )
            conn.commit()
        finally:
            conn.close()
