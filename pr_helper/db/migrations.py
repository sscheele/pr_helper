from __future__ import annotations

import sqlite3


SCHEMA = """
CREATE TABLE IF NOT EXISTS prs (
    id                          TEXT PRIMARY KEY,   -- GitHub PR node ID
    repo                        TEXT NOT NULL,
    number                      INTEGER NOT NULL,
    title                       TEXT NOT NULL,
    author_github               TEXT NOT NULL,
    author_slack                TEXT,
    state                       TEXT NOT NULL,      -- draft | assignment_pending | open | merged | closed
    published_at                TEXT,               -- ISO8601 UTC
    closed_at                   TEXT,               -- ISO8601 UTC
    slack_thread_ts             TEXT,
    designated_reviewer_github  TEXT,
    designated_reviewer_slack   TEXT,
    responsible_party           TEXT,               -- github login
    responsible_since           TEXT,               -- ISO8601 UTC
    muted_until                 TEXT,               -- ISO8601 UTC, NULL if not muted
    UNIQUE(repo, number)
);

CREATE TABLE IF NOT EXISTS review_rounds (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    pr_id               TEXT NOT NULL,
    round_number        INTEGER NOT NULL,
    review_requested_at TEXT NOT NULL,              -- ISO8601 UTC
    review_submitted_at TEXT,                       -- ISO8601 UTC, NULL until submitted
    outcome             TEXT,                       -- approved | changes_requested
    FOREIGN KEY (pr_id) REFERENCES prs(id)
);

CREATE TABLE IF NOT EXISTS time_segments (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    pr_id           TEXT NOT NULL,
    segment_type    TEXT NOT NULL,  -- waiting_on_reviewer | waiting_on_contributor
    started_at      TEXT NOT NULL,  -- ISO8601 UTC
    ended_at        TEXT,           -- ISO8601 UTC, NULL if still open
    FOREIGN KEY (pr_id) REFERENCES prs(id)
);

CREATE TABLE IF NOT EXISTS github_slack_map (
    github_login    TEXT PRIMARY KEY,
    slack_user_id   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS queued_messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    queued_at   TEXT NOT NULL,      -- ISO8601 UTC
    channel     TEXT NOT NULL,      -- Slack channel ID or user ID (for DMs)
    thread_ts   TEXT,               -- NULL for new messages
    payload     TEXT NOT NULL,      -- JSON-serialized Slack message kwargs
    delivered   INTEGER NOT NULL DEFAULT 0
);
"""


def run_migrations(conn: sqlite3.Connection) -> None:
    """Create all tables if they don't exist. Idempotent."""
    conn.executescript(SCHEMA)
    # Add columns introduced after initial schema (ALTER TABLE ignores existing columns)
    _add_column_if_missing(conn, "prs", "pending_reviewer_count", "INTEGER")
    conn.commit()


def _add_column_if_missing(
    conn: sqlite3.Connection, table: str, column: str, col_type: str
) -> None:
    existing = {
        row[1]
        for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
    }
    if column not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_type}")
