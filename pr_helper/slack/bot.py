"""
Slack Bolt app setup. Registers all listeners.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone

from slack_bolt import App

from pr_helper.config.schema import AppConfig
from pr_helper.db import queries
from pr_helper.services.work_hours import next_work_start

logger = logging.getLogger(__name__)

# Regex for mute commands: "mute 4 hours", "mute 1 day", etc.
_MUTE_RE = re.compile(
    r"\bmute\s+(\d+)\s+(hour|hours|hr|hrs|day|days)\b",
    re.IGNORECASE,
)


def create_bolt_app(config: AppConfig, db_conn_fn, messenger, scheduler) -> App:
    """Create and configure the Slack Bolt app."""
    app = App(
        token=config.slack.bot_token,
        signing_secret=None,  # We use app_token for Socket Mode or verify in Flask
    )

    # Register /pr-status command
    from pr_helper.slack.commands import register_commands
    register_commands(app, config, db_conn_fn, messenger)

    # Register DM message handler for mute commands
    @app.event("message")
    def handle_dm_message(event, say, client):
        # Only handle DMs (channel type = "im")
        if event.get("channel_type") != "im":
            return
        text = event.get("text", "")
        match = _MUTE_RE.search(text)
        if not match:
            return

        amount = int(match.group(1))
        unit = match.group(2).lower().rstrip("s")  # "hour" or "day"

        user_id = event.get("user")
        if not user_id:
            return

        conn = db_conn_fn()

        # Find PRs where this user is the responsible party
        # We need to look up their github login first
        slack_row = conn.execute(
            "SELECT github_login FROM github_slack_map WHERE slack_user_id = ?",
            (user_id,),
        ).fetchone()
        if not slack_row:
            return

        github_login = slack_row["github_login"]

        # Find the most recently active PR they're responsible for
        pr = conn.execute(
            """
            SELECT * FROM prs
            WHERE responsible_party = ? AND state = 'open'
            ORDER BY responsible_since DESC
            LIMIT 1
            """,
            (github_login,),
        ).fetchone()

        if not pr:
            return

        now = datetime.now(timezone.utc)
        if unit == "hour":
            delta = timedelta(hours=amount)
        else:
            delta = timedelta(days=amount)

        muted_until = now + delta
        # Round forward to next work start if muted_until is outside work hours
        if not _is_work_time(muted_until, config):
            muted_until = next_work_start(config.work_hours, after=muted_until)

        queries.update_pr(conn, pr["id"], muted_until=muted_until.isoformat())

        # Reschedule idle reminder
        job_id = f"idle_reminder_{pr['id']}"
        try:
            scheduler.reschedule_job(job_id, trigger="date", run_date=muted_until)
        except Exception:
            # Job might not exist yet; that's fine
            pass

        from pr_helper.slack.formatting import mute_acknowledgement
        resume_local = muted_until.astimezone(config.work_hours.tz)
        resume_str = resume_local.strftime("%A %-I:%M%p").replace(":00", "")
        try:
            client.chat_postMessage(
                channel=user_id,
                text=mute_acknowledgement(pr["number"], resume_str),
            )
        except Exception:
            logger.exception("Failed to send mute acknowledgement")

    return app


def _is_work_time(dt: datetime, config: AppConfig) -> bool:
    from pr_helper.services.work_hours import is_work_hours
    return is_work_hours(dt, config.work_hours)
