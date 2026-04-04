from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

_local = threading.local()
_db_path: str = ""


def init_db(db_path: str) -> None:
    """Set the database path for the application. Call once at startup."""
    global _db_path
    _db_path = db_path


def get_db() -> sqlite3.Connection:
    """
    Return a thread-local SQLite connection.
    Creates a new connection if one doesn't exist for this thread.
    """
    if not _db_path:
        raise RuntimeError("Database not initialized. Call init_db() first.")

    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(
            _db_path,
            check_same_thread=False,
            detect_types=sqlite3.PARSE_DECLTYPES | sqlite3.PARSE_COLNAMES,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA synchronous=NORMAL")
        _local.conn = conn
    return conn
