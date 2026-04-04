"""
Handles pull_request_review: submitted events.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from pr_helper.db import queries
from pr_helper.github.events import ReviewEvent
from pr_helper.services import identity, pr_lifecycle

logger = logging.getLogger(__name__)


def handle(event: ReviewEvent, ctx: dict) -> None:
    conn = ctx["db_conn_fn"]()
    config = ctx["config"]
    messenger = ctx["messenger"]
    scheduler = ctx["scheduler"]
    identity_map = ctx["identity_map"]

    # Ignore comment-only reviews
    if event.state == "commented":
        return

    pr = queries.get_pr(conn, event.pr_node_id)
    if pr is None or pr["state"] != "open":
        logger.debug("Ignoring review event for unknown/non-open PR %s", event.pr_node_id)
        return

    # Cancel current idle reminder — responsible party is about to change
    _cancel_idle_jobs(scheduler, event.pr_node_id)

    thread_ts = pr["slack_thread_ts"]
    author_login = pr["author_github"]
    reviewer_login = pr["designated_reviewer_github"]

    author_mention = identity.slack_mention(author_login, conn, identity_map)
    reviewer_mention = identity.slack_mention(reviewer_login, conn, identity_map)

    now_utc = datetime.now(timezone.utc).isoformat()

    if event.state == "changes_requested":
        # Ball goes to contributor
        queries.close_review_round(conn, event.pr_node_id, "changes_requested", now_utc)
        pr_lifecycle.set_responsible_party(
            conn, event.pr_node_id, author_login, "waiting_on_contributor", at=now_utc
        )

        from pr_helper.slack.formatting import changes_requested
        if thread_ts:
            messenger.post_to_channel(
                changes_requested(author_mention, reviewer_mention),
                thread_ts=thread_ts,
            )

        # Schedule idle reminder for author
        from pr_helper.scheduler.jobs import schedule_idle_check
        schedule_idle_check(scheduler, event.pr_node_id, config)

        logger.info("PR %s: changes requested → @%s", event.pr_node_id, author_login)

    elif event.state == "approved":
        # Ball goes to contributor (to merge)
        queries.close_review_round(conn, event.pr_node_id, "approved", now_utc)
        pr_lifecycle.set_responsible_party(
            conn, event.pr_node_id, author_login, "waiting_on_contributor", at=now_utc
        )

        from pr_helper.slack.formatting import approved
        if thread_ts:
            messenger.post_to_channel(
                approved(author_mention, reviewer_mention),
                thread_ts=thread_ts,
            )

        # Schedule idle reminder for author (to merge)
        from pr_helper.scheduler.jobs import schedule_idle_check
        schedule_idle_check(scheduler, event.pr_node_id, config)

        logger.info("PR %s: approved → @%s (to merge)", event.pr_node_id, author_login)


def _cancel_idle_jobs(scheduler, pr_id: str) -> None:
    for suffix in ("idle_check", "idle_reminder"):
        try:
            scheduler.remove_job(f"{suffix}_{pr_id}")
        except Exception:
            pass
