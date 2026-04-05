"""
Handles pull_request: opened and ready_for_review events.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from pr_helper.db import queries
from pr_helper.github.events import PREvent
from pr_helper.services import identity, pr_lifecycle

logger = logging.getLogger(__name__)


def handle(event: PREvent, ctx: dict) -> None:
    """Handle a PR being opened or transitioning from draft to ready."""
    conn = ctx["db_conn_fn"]()
    config = ctx["config"]
    messenger = ctx["messenger"]
    scheduler = ctx["scheduler"]
    identity_map = ctx["identity_map"]

    # Skip draft PRs
    if event.draft:
        logger.debug("Ignoring draft PR %s#%d", event.repo, event.number)
        return

    now_utc = datetime.now(timezone.utc).isoformat()

    # Resolve Slack IDs
    author_slack = identity.github_to_slack(event.author.login, conn, identity_map)

    # Insert or update PR record
    existing = queries.get_pr(conn, event.pr_node_id)
    if existing is None:
        queries.upsert_pr(
            conn,
            id=event.pr_node_id,
            repo=event.repo,
            number=event.number,
            title=event.title,
            author_github=event.author.login,
            author_slack=author_slack,
            state="assignment_pending",  # will be updated below
            published_at=event.created_at or now_utc,
        )
    else:
        # Converting from draft — clear any draft state
        queries.update_pr(conn, event.pr_node_id, title=event.title)

    reviewer_count = len(event.requested_reviewers)

    if reviewer_count == 1:
        _handle_single_reviewer(event, ctx, conn)
    else:
        _handle_wrong_reviewer_count(event, ctx, conn, reviewer_count)


def _handle_single_reviewer(event: PREvent, ctx: dict, conn) -> None:
    """PR has exactly one reviewer — announce and set up tracking."""
    from pr_helper.handlers.pr_reviewer import _announce_pr_and_start_tracking
    _announce_pr_and_start_tracking(event, ctx, conn, event.requested_reviewers[0].login)


def _handle_wrong_reviewer_count(
    event: PREvent, ctx: dict, conn, reviewer_count: int
) -> None:
    """PR has 0 or 2+ reviewers — enter assignment_pending state."""
    config = ctx["config"]
    scheduler = ctx["scheduler"]
    identity_map = ctx["identity_map"]
    messenger = ctx["messenger"]

    pr_lifecycle.transition(conn, event.pr_node_id, "assignment_pending")
    queries.update_pr(conn, event.pr_node_id, pending_reviewer_count=reviewer_count)

    logger.info(
        "PR %s#%d entered assignment_pending (reviewer count: %d)",
        event.repo, event.number, reviewer_count,
    )

    # Schedule initial check after grace period
    from pr_helper.scheduler.jobs import schedule_assignment_check
    schedule_assignment_check(
        scheduler=scheduler,
        pr_id=event.pr_node_id,
        config=config,
    )


def handle_converted_to_draft(event: PREvent, ctx: dict) -> None:
    """PR was converted back to draft — cancel pending state silently."""
    conn = ctx["db_conn_fn"]()
    scheduler = ctx["scheduler"]

    pr = queries.get_pr(conn, event.pr_node_id)
    if pr is None:
        return

    if pr["state"] in ("assignment_pending", "open"):
        pr_lifecycle.transition(conn, event.pr_node_id, "draft")
        # Cancel any pending jobs
        _cancel_all_pr_jobs(scheduler, event.pr_node_id)
        logger.info("PR %s#%d converted back to draft — state cleared", event.repo, event.number)


def _cancel_all_pr_jobs(scheduler, pr_id: str) -> None:
    for suffix in ("assignment_check", "assignment_reminder", "idle_check", "idle_reminder"):
        job_id = f"{suffix}_{pr_id}"
        try:
            scheduler.remove_job(job_id)
        except Exception:
            pass
