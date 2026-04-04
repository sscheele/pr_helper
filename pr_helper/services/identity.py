"""
GitHub ↔ Slack identity resolution.
"""
from __future__ import annotations

import sqlite3

from pr_helper.db import queries


def github_to_slack(
    github_login: str,
    conn: sqlite3.Connection,
    identity_map: dict[str, str] | None = None,
) -> str | None:
    """
    Resolve a GitHub login to a Slack user ID.
    Checks the in-memory identity_map first, then the DB.
    Returns None if not found.
    """
    if identity_map and github_login in identity_map:
        return identity_map[github_login]
    return queries.get_slack_user_id(conn, github_login)


def slack_mention(
    github_login: str,
    conn: sqlite3.Connection,
    identity_map: dict[str, str] | None = None,
) -> str:
    """
    Return a Slack mention string for a GitHub user.
    Uses <@UXXXXXXX> if found, otherwise falls back to plain @github_login.
    """
    slack_id = github_to_slack(github_login, conn, identity_map)
    if slack_id:
        return f"<@{slack_id}>"
    return f"@{github_login}"
