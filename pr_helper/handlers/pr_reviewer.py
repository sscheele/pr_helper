"""
Handles review_requested and review_request_removed events.
Also contains the shared logic for announcing a PR thread.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from pr_helper.db import queries
from pr_helper.github.events import PREvent
from pr_helper.services import identity, pr_lifecycle

logger = logging.getLogger(__name__)


def handle(event: PREvent, ctx: dict) -> None:
    """Handle reviewer being added or removed."""
    conn = ctx["db_conn_fn"]()
    scheduler = ctx["scheduler"]

    pr = queries.get_pr(conn, event.pr_node_id)
    if pr is None:
        # We haven't seen this PR yet — treat like a new open PR
        from pr_helper.handlers.pr_opened import handle as handle_opened
        handle_opened(event, ctx)
        return

    if event.draft:
        return  # Ignore reviewer changes on draft PRs

    reviewer_count = len(event.requested_reviewers)

    if reviewer_count == 1:
        reviewer_login = event.requested_reviewers[0].login
        _handle_one_reviewer(event, ctx, conn, pr, reviewer_login)
    elif reviewer_count == 0:
        _handle_zero_reviewers(event, ctx, conn, pr)
    else:
        _handle_multiple_reviewers(event, ctx, conn, pr, reviewer_count)


def _handle_one_reviewer(event: PREvent, ctx, conn, pr, reviewer_login: str) -> None:
    """Exactly one reviewer — either announce or update existing thread."""
    scheduler = ctx["scheduler"]
    config = ctx["config"]

    old_reviewer = pr["designated_reviewer_github"]

    if pr["state"] == "assignment_pending":
        # Assignment resolved — clear pending state
        _cancel_assignment_jobs(scheduler, event.pr_node_id)
        _announce_pr_and_start_tracking(event, ctx, conn, reviewer_login)

    elif pr["state"] == "open":
        if old_reviewer != reviewer_login:
            # Reviewer changed
            _cancel_idle_jobs(scheduler, event.pr_node_id)

            old_mention = identity.slack_mention(old_reviewer, conn, ctx["identity_map"]) if old_reviewer else "@unknown"
            new_mention = identity.slack_mention(reviewer_login, conn, ctx["identity_map"])

            from pr_helper.slack.formatting import reviewer_updated
            thread_ts = pr["slack_thread_ts"]
            if thread_ts:
                ctx["messenger"].post_to_channel(
                    reviewer_updated(old_mention, new_mention),
                    thread_ts=thread_ts,
                )

            # Update reviewer
            new_reviewer_slack = identity.github_to_slack(reviewer_login, conn, ctx["identity_map"])
            queries.update_pr(
                conn, event.pr_node_id,
                designated_reviewer_github=reviewer_login,
                designated_reviewer_slack=new_reviewer_slack,
            )
            pr_lifecycle.set_responsible_party(
                conn, event.pr_node_id, reviewer_login, "waiting_on_reviewer"
            )

            from pr_helper.scheduler.jobs import schedule_idle_check
            schedule_idle_check(scheduler, event.pr_node_id, config)
    else:
        logger.debug("Ignoring reviewer change for PR in state %s", pr["state"])


def _handle_zero_reviewers(event: PREvent, ctx, conn, pr) -> None:
    """No reviewers — enter or remain in assignment_pending."""
    scheduler = ctx["scheduler"]
    config = ctx["config"]

    queries.update_pr(conn, event.pr_node_id, pending_reviewer_count=0)
    if pr["state"] != "assignment_pending":
        pr_lifecycle.transition(conn, event.pr_node_id, "assignment_pending")
        _cancel_idle_jobs(scheduler, event.pr_node_id)

        from pr_helper.scheduler.jobs import schedule_assignment_check
        schedule_assignment_check(scheduler, event.pr_node_id, config)


def _handle_multiple_reviewers(event: PREvent, ctx, conn, pr, count: int) -> None:
    """Multiple reviewers — enter or remain in assignment_pending."""
    scheduler = ctx["scheduler"]
    config = ctx["config"]

    queries.update_pr(conn, event.pr_node_id, pending_reviewer_count=count)
    if pr["state"] != "assignment_pending":
        pr_lifecycle.transition(conn, event.pr_node_id, "assignment_pending")
        _cancel_idle_jobs(scheduler, event.pr_node_id)

        from pr_helper.scheduler.jobs import schedule_assignment_check
        schedule_assignment_check(scheduler, event.pr_node_id, config)


def _announce_pr_and_start_tracking(
    event: PREvent, ctx: dict, conn, reviewer_login: str
) -> None:
    """
    Post the PR thread announcement and initialize tracking state.
    Called when a PR first gets exactly one reviewer.
    """
    config = ctx["config"]
    messenger = ctx["messenger"]
    scheduler = ctx["scheduler"]
    identity_map = ctx["identity_map"]

    author_mention = identity.slack_mention(event.author.login, conn, identity_map)
    reviewer_mention = identity.slack_mention(reviewer_login, conn, identity_map)
    reviewer_slack = identity.github_to_slack(reviewer_login, conn, identity_map)

    from pr_helper.slack.formatting import pr_thread_announcement
    text = pr_thread_announcement(
        repo=event.repo,
        number=event.number,
        title=event.title,
        author_mention=author_mention,
        reviewer_mention=reviewer_mention,
        pr_url=event.pr_url,
    )

    # Update PR state + reviewer
    pr_lifecycle.transition(conn, event.pr_node_id, "open")
    queries.update_pr(
        conn, event.pr_node_id,
        designated_reviewer_github=reviewer_login,
        designated_reviewer_slack=reviewer_slack,
        published_at=event.created_at or datetime.now(timezone.utc).isoformat(),
    )
    pr_lifecycle.set_responsible_party(
        conn, event.pr_node_id, reviewer_login, "waiting_on_reviewer"
    )
    queries.start_review_round(conn, event.pr_node_id)

    # Post thread to channel and capture thread_ts
    ts = messenger.post_to_channel(text)
    if ts:
        queries.update_pr(conn, event.pr_node_id, slack_thread_ts=ts)

    # Schedule idle check
    from pr_helper.scheduler.jobs import schedule_idle_check
    schedule_idle_check(scheduler, event.pr_node_id, config)

    logger.info(
        "PR %s#%d announced to channel with reviewer @%s",
        event.repo, event.number, reviewer_login,
    )


def _cancel_assignment_jobs(scheduler, pr_id: str) -> None:
    for suffix in ("assignment_check", "assignment_reminder"):
        try:
            scheduler.remove_job(f"{suffix}_{pr_id}")
        except Exception:
            pass


def _cancel_idle_jobs(scheduler, pr_id: str) -> None:
    for suffix in ("idle_check", "idle_reminder"):
        try:
            scheduler.remove_job(f"{suffix}_{pr_id}")
        except Exception:
            pass
