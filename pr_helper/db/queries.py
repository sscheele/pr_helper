"""
All database queries for PR Helper. No SQL lives outside this module.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# PRs
# ---------------------------------------------------------------------------

def upsert_pr(conn: sqlite3.Connection, **fields: Any) -> None:
    """Insert or replace a PR record."""
    keys = list(fields.keys())
    placeholders = ", ".join("?" for _ in keys)
    cols = ", ".join(keys)
    values = [fields[k] for k in keys]
    conn.execute(
        f"INSERT OR REPLACE INTO prs ({cols}) VALUES ({placeholders})",
        values,
    )
    conn.commit()


def get_pr(conn: sqlite3.Connection, pr_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM prs WHERE id = ?", (pr_id,)).fetchone()


def get_pr_by_repo_number(
    conn: sqlite3.Connection, repo: str, number: int
) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM prs WHERE repo = ? AND number = ?", (repo, number)
    ).fetchone()


def update_pr(conn: sqlite3.Connection, pr_id: str, **fields: Any) -> None:
    if not fields:
        return
    set_clause = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [pr_id]
    conn.execute(f"UPDATE prs SET {set_clause} WHERE id = ?", values)
    conn.commit()


def get_open_prs(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Return all PRs in assignment_pending or open state."""
    return conn.execute(
        "SELECT * FROM prs WHERE state IN ('assignment_pending', 'open') ORDER BY published_at ASC"
    ).fetchall()


def get_prs_by_state(conn: sqlite3.Connection, state: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM prs WHERE state = ? ORDER BY published_at ASC", (state,)
    ).fetchall()


def get_prs_waiting_on_reviewer(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Return open PRs where the responsible party is the reviewer."""
    return conn.execute(
        """
        SELECT p.* FROM prs p
        WHERE p.state = 'open'
          AND p.responsible_party = p.designated_reviewer_github
        ORDER BY p.responsible_since ASC
        """
    ).fetchall()


def get_recently_closed_prs(
    conn: sqlite3.Connection, since_utc: str
) -> list[sqlite3.Row]:
    """Return closed/merged PRs closed after since_utc, for digest stats."""
    return conn.execute(
        "SELECT * FROM prs WHERE state IN ('merged', 'closed') AND closed_at >= ?",
        (since_utc,),
    ).fetchall()


# ---------------------------------------------------------------------------
# Time segments
# ---------------------------------------------------------------------------

def open_time_segment(
    conn: sqlite3.Connection,
    pr_id: str,
    segment_type: str,
    started_at: str | None = None,
) -> int:
    """Insert a new open time segment. Returns the row id."""
    started_at = started_at or _now_utc()
    cur = conn.execute(
        "INSERT INTO time_segments (pr_id, segment_type, started_at) VALUES (?, ?, ?)",
        (pr_id, segment_type, started_at),
    )
    conn.commit()
    return cur.lastrowid  # type: ignore[return-value]


def close_open_segments(
    conn: sqlite3.Connection,
    pr_id: str,
    segment_type: str | None = None,
    ended_at: str | None = None,
) -> None:
    """Close all open time segments for a PR, optionally filtered by type."""
    ended_at = ended_at or _now_utc()
    if segment_type:
        conn.execute(
            "UPDATE time_segments SET ended_at = ? WHERE pr_id = ? AND segment_type = ? AND ended_at IS NULL",
            (ended_at, pr_id, segment_type),
        )
    else:
        conn.execute(
            "UPDATE time_segments SET ended_at = ? WHERE pr_id = ? AND ended_at IS NULL",
            (ended_at, pr_id),
        )
    conn.commit()


def get_time_segments(
    conn: sqlite3.Connection, pr_id: str
) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM time_segments WHERE pr_id = ? ORDER BY started_at ASC",
        (pr_id,),
    ).fetchall()


# ---------------------------------------------------------------------------
# Review rounds
# ---------------------------------------------------------------------------

def start_review_round(
    conn: sqlite3.Connection,
    pr_id: str,
    review_requested_at: str | None = None,
) -> int:
    """Start a new review round. Returns round_number."""
    review_requested_at = review_requested_at or _now_utc()
    existing = conn.execute(
        "SELECT COUNT(*) FROM review_rounds WHERE pr_id = ?", (pr_id,)
    ).fetchone()[0]
    round_number = existing + 1
    conn.execute(
        "INSERT INTO review_rounds (pr_id, round_number, review_requested_at) VALUES (?, ?, ?)",
        (pr_id, round_number, review_requested_at),
    )
    conn.commit()
    return round_number


def close_review_round(
    conn: sqlite3.Connection,
    pr_id: str,
    outcome: str,
    review_submitted_at: str | None = None,
) -> None:
    """Close the most recent open review round."""
    review_submitted_at = review_submitted_at or _now_utc()
    conn.execute(
        """
        UPDATE review_rounds
        SET outcome = ?, review_submitted_at = ?
        WHERE pr_id = ? AND review_submitted_at IS NULL
        ORDER BY round_number DESC
        LIMIT 1
        """,
        (outcome, review_submitted_at, pr_id),
    )
    conn.commit()


def get_review_round_count(conn: sqlite3.Connection, pr_id: str) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM review_rounds WHERE pr_id = ?", (pr_id,)
    ).fetchone()[0]


# ---------------------------------------------------------------------------
# GitHub ↔ Slack identity map
# ---------------------------------------------------------------------------

def upsert_github_slack_map(
    conn: sqlite3.Connection, github_login: str, slack_user_id: str
) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO github_slack_map (github_login, slack_user_id) VALUES (?, ?)",
        (github_login, slack_user_id),
    )
    conn.commit()


def get_slack_user_id(
    conn: sqlite3.Connection, github_login: str
) -> str | None:
    row = conn.execute(
        "SELECT slack_user_id FROM github_slack_map WHERE github_login = ?",
        (github_login,),
    ).fetchone()
    return row["slack_user_id"] if row else None


def bulk_upsert_identity_map(
    conn: sqlite3.Connection, identity_map: dict[str, str]
) -> None:
    conn.executemany(
        "INSERT OR REPLACE INTO github_slack_map (github_login, slack_user_id) VALUES (?, ?)",
        identity_map.items(),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Queued messages (work-hours gate)
# ---------------------------------------------------------------------------

def enqueue_message(
    conn: sqlite3.Connection,
    channel: str,
    payload: dict[str, Any],
    thread_ts: str | None = None,
) -> None:
    conn.execute(
        "INSERT INTO queued_messages (queued_at, channel, thread_ts, payload) VALUES (?, ?, ?, ?)",
        (_now_utc(), channel, thread_ts, json.dumps(payload)),
    )
    conn.commit()


def get_pending_messages(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM queued_messages WHERE delivered = 0 ORDER BY queued_at ASC"
    ).fetchall()


def mark_message_delivered(conn: sqlite3.Connection, msg_id: int) -> None:
    conn.execute(
        "UPDATE queued_messages SET delivered = 1 WHERE id = ?", (msg_id,)
    )
    conn.commit()
