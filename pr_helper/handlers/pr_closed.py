"""
Handles pull_request: closed events (merged or closed without merge).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from pr_helper.db import queries
from pr_helper.github.events import PREvent
from pr_helper.services import identity, pr_lifecycle
from pr_helper.services.time_accounting import format_duration, parse_utc, work_hours_duration

logger = logging.getLogger(__name__)


def handle(event: PREvent, ctx: dict) -> None:
    conn = ctx["db_conn_fn"]()
    config = ctx["config"]
    messenger = ctx["messenger"]
    scheduler = ctx["scheduler"]
    identity_map = ctx["identity_map"]

    pr = queries.get_pr(conn, event.pr_node_id)
    if pr is None:
        logger.debug("Ignoring close event for unknown PR %s", event.pr_node_id)
        return

    if pr["state"] in ("merged", "closed"):
        logger.debug("PR %s already closed, ignoring duplicate event", event.pr_node_id)
        return

    now_utc = datetime.now(timezone.utc).isoformat()
    closed_at = event.closed_at or event.merged_at or now_utc

    # Cancel all pending jobs
    _cancel_all_pr_jobs(scheduler, event.pr_node_id)

    # Close all open time segments
    queries.close_open_segments(conn, event.pr_node_id, ended_at=closed_at)

    new_state = "merged" if event.merged else "closed"
    pr_lifecycle.transition(conn, event.pr_node_id, new_state, extra_fields={"closed_at": closed_at})

    thread_ts = pr["slack_thread_ts"]
    if not thread_ts:
        logger.debug("PR %s has no Slack thread — not posting closing message", event.pr_node_id)
        return

    author_login = pr["author_github"]
    reviewer_login = pr["designated_reviewer_github"]
    opened_at = pr["published_at"] or event.created_at or now_utc

    if event.merged:
        author_mention = identity.slack_mention(author_login, conn, identity_map)
        reviewer_mention = identity.slack_mention(reviewer_login or "", conn, identity_map)

        # Gather time segments for breakdown
        segments = queries.get_time_segments(conn, event.pr_node_id)
        segment_dicts = []
        for seg in segments:
            if seg["ended_at"]:
                duration = work_hours_duration(
                    parse_utc(seg["started_at"]),
                    parse_utc(seg["ended_at"]),
                    config.work_hours,
                )
                segment_dicts.append({"type": seg["segment_type"], "duration": duration})

        round_count = queries.get_review_round_count(conn, event.pr_node_id)

        from pr_helper.slack.formatting import pr_merged
        text = pr_merged(
            author_mention=author_mention,
            reviewer_mention=reviewer_mention,
            opened_at_str=opened_at,
            closed_at_str=closed_at,
            segments=segment_dicts,
            round_count=round_count,
            cfg=config.work_hours,
        )
    else:
        from pr_helper.slack.formatting import pr_closed_without_merge
        text = pr_closed_without_merge(
            opened_at_str=opened_at,
            closed_at_str=closed_at,
            cfg=config.work_hours,
        )

    messenger.post_to_channel(text, thread_ts=thread_ts)
    logger.info("PR %s closed (%s)", event.pr_node_id, new_state)


def _cancel_all_pr_jobs(scheduler, pr_id: str) -> None:
    for suffix in ("assignment_check", "assignment_reminder", "idle_check", "idle_reminder"):
        try:
            scheduler.remove_job(f"{suffix}_{pr_id}")
        except Exception:
            pass
