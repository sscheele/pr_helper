"""
Slack slash command handlers.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from slack_bolt import App

from pr_helper.config.schema import AppConfig
from pr_helper.db import queries
from pr_helper.services.identity import slack_mention
from pr_helper.services.time_accounting import format_duration, parse_utc, work_hours_duration
from pr_helper.slack import formatting

logger = logging.getLogger(__name__)


def register_commands(app: App, config: AppConfig, db_conn_fn, messenger) -> None:
    @app.command("/pr-status")
    def pr_status(ack, respond):
        ack()
        try:
            text = _build_pr_status(config, db_conn_fn)
            respond(text=text)
        except Exception:
            logger.exception("Error handling /pr-status")
            respond(text="Error fetching PR status.")


def _build_pr_status(config: AppConfig, db_conn_fn) -> str:
    conn = db_conn_fn()
    now = datetime.now(timezone.utc)
    open_prs = queries.get_prs_waiting_on_reviewer(conn)

    pr_dicts = []
    for pr in open_prs:
        reviewer = pr["designated_reviewer_github"]
        reviewer_mention = slack_mention(reviewer, conn)
        responsible_since = parse_utc(pr["responsible_since"])
        waiting = work_hours_duration(responsible_since, now, config.work_hours)
        pr_dicts.append({
            "number": pr["number"],
            "title": pr["title"],
            "reviewer_mention": reviewer_mention,
            "waiting_duration": format_duration(waiting),
        })

    # Sort by waiting duration descending
    pr_dicts.sort(key=lambda p: p["waiting_duration"], reverse=True)
    return formatting.pr_status_list(pr_dicts)
