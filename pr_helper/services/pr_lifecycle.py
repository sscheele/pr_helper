"""
PR state machine and responsible party management.
"""
from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timezone

from pr_helper.db import queries

logger = logging.getLogger(__name__)

# Valid state transitions
VALID_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"assignment_pending", "open", "closed"},
    "assignment_pending": {"open", "draft", "closed"},
    "open": {"merged", "closed", "draft"},  # draft = converted back to draft
    "merged": set(),
    "closed": set(),
}


def transition(
    conn: sqlite3.Connection,
    pr_id: str,
    new_state: str,
    extra_fields: dict | None = None,
) -> str:
    """
    Transition a PR to a new state. Returns the previous state.
    Raises ValueError for invalid transitions.
    """
    pr = queries.get_pr(conn, pr_id)
    if pr is None:
        raise ValueError(f"PR not found: {pr_id!r}")

    old_state = pr["state"]
    allowed = VALID_TRANSITIONS.get(old_state, set())

    if new_state not in allowed:
        logger.warning(
            "Invalid state transition %r → %r for PR %s (ignoring)",
            old_state, new_state, pr_id,
        )
        return old_state

    fields: dict = {"state": new_state}
    if extra_fields:
        fields.update(extra_fields)

    queries.update_pr(conn, pr_id, **fields)
    logger.info("PR %s: %s → %s", pr_id, old_state, new_state)
    return old_state


def set_responsible_party(
    conn: sqlite3.Connection,
    pr_id: str,
    github_login: str,
    segment_type: str,
    at: str | None = None,
) -> None:
    """
    Set the responsible party for a PR and open a new time segment.
    Closes any existing open segments first.
    """
    at = at or datetime.now(timezone.utc).isoformat()
    queries.close_open_segments(conn, pr_id, ended_at=at)
    queries.update_pr(conn, pr_id, responsible_party=github_login, responsible_since=at, muted_until=None)
    queries.open_time_segment(conn, pr_id, segment_type, started_at=at)
    logger.debug("PR %s: responsible party → %s (%s)", pr_id, github_login, segment_type)
