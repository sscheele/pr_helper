"""
GitHub event dispatcher. Routes webhook payloads to the right handler.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# These are set by app.py at startup
_messenger = None
_config = None
_db_conn_fn = None
_scheduler = None
_github_client = None
_identity_map: dict = {}


def init_handlers(messenger, config, db_conn_fn, scheduler, github_client, identity_map):
    global _messenger, _config, _db_conn_fn, _scheduler, _github_client, _identity_map
    _messenger = messenger
    _config = config
    _db_conn_fn = db_conn_fn
    _scheduler = scheduler
    _github_client = github_client
    _identity_map = identity_map


def dispatch_github_event(event_type: str, payload: dict) -> None:
    """Route a GitHub webhook event to the appropriate handler."""
    action = payload.get("action", "")

    if event_type == "pull_request":
        _dispatch_pr(action, payload)
    elif event_type == "pull_request_review":
        _dispatch_review(action, payload)
    else:
        logger.debug("Ignoring unhandled event type: %s", event_type)


def _dispatch_pr(action: str, payload: dict) -> None:
    from pr_helper.github.events import parse_pr_event
    from pr_helper.handlers import pr_opened, pr_reviewer, pr_closed

    event = parse_pr_event(payload)

    ctx = _make_ctx()

    if action in ("opened", "ready_for_review"):
        pr_opened.handle(event, ctx)
    elif action == "converted_to_draft":
        pr_opened.handle_converted_to_draft(event, ctx)
    elif action in ("review_requested", "review_request_removed"):
        pr_reviewer.handle(event, ctx)
    elif action == "closed":
        pr_closed.handle(event, ctx)
    elif action == "edited":
        # Title change — update in DB if we know about this PR
        conn = _db_conn_fn()
        from pr_helper.db.queries import update_pr, get_pr
        pr = get_pr(conn, event.pr_node_id)
        if pr:
            update_pr(conn, event.pr_node_id, title=event.title)
    else:
        logger.debug("Ignoring PR action: %s", action)


def _dispatch_review(action: str, payload: dict) -> None:
    if action != "submitted":
        return
    from pr_helper.github.events import parse_review_event
    from pr_helper.handlers import pr_review

    event = parse_review_event(payload)
    ctx = _make_ctx()
    pr_review.handle(event, ctx)


def _make_ctx() -> dict:
    return {
        "messenger": _messenger,
        "config": _config,
        "db_conn_fn": _db_conn_fn,
        "scheduler": _scheduler,
        "github_client": _github_client,
        "identity_map": _identity_map,
    }
