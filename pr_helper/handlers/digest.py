"""
Daily digest logic.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from pr_helper.db import queries
from pr_helper.services.identity import slack_mention
from pr_helper.services.time_accounting import format_duration, parse_utc, work_hours_duration

logger = logging.getLogger(__name__)


def build_and_send_digest(config, db_conn_fn, messenger) -> None:
    """Build the daily digest and post it to the channel."""
    conn = db_conn_fn()
    now = datetime.now(timezone.utc)
    seven_days_ago = (now - timedelta(days=7)).isoformat()

    # Open PRs waiting on reviewer
    open_prs = queries.get_prs_waiting_on_reviewer(conn)
    pr_dicts = []
    for pr in open_prs:
        reviewer_login = pr["designated_reviewer_github"]
        reviewer_mention = slack_mention(reviewer_login, conn)
        responsible_since = parse_utc(pr["responsible_since"])
        waiting = work_hours_duration(responsible_since, now, config.work_hours)
        pr_dicts.append({
            "number": pr["number"],
            "title": pr["title"],
            "reviewer_mention": reviewer_mention,
            "waiting_duration": format_duration(waiting),
            "waiting_seconds": waiting.total_seconds(),
        })

    # Sort by waiting time descending
    pr_dicts.sort(key=lambda p: p["waiting_seconds"], reverse=True)

    # Rolling 7-day stats from closed PRs
    recent_closed = queries.get_recently_closed_prs(conn, seven_days_ago)
    reviewer_waits = []
    contributor_waits = []

    for pr in recent_closed:
        segs = queries.get_time_segments(conn, pr["id"])
        for seg in segs:
            if not seg["ended_at"]:
                continue
            duration = work_hours_duration(
                parse_utc(seg["started_at"]),
                parse_utc(seg["ended_at"]),
                config.work_hours,
            )
            if seg["segment_type"] == "waiting_on_reviewer":
                reviewer_waits.append(duration)
            elif seg["segment_type"] == "waiting_on_contributor":
                contributor_waits.append(duration)

    avg_reviewer = _avg_duration(reviewer_waits)
    avg_contributor = _avg_duration(contributor_waits)
    avg_total = avg_reviewer + avg_contributor

    from pr_helper.slack.formatting import daily_digest
    text = daily_digest(
        open_prs=pr_dicts,
        avg_review_time_str=format_duration(avg_total),
        avg_reviewer_wait_str=format_duration(avg_reviewer),
        avg_contributor_wait_str=format_duration(avg_contributor),
    )

    messenger.post_to_channel(text)
    logger.info("Daily digest posted (%d open PRs)", len(pr_dicts))


def _avg_duration(durations: list) -> timedelta:
    if not durations:
        return timedelta(0)
    total = sum(durations, timedelta(0))
    return total / len(durations)
