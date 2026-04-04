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

    from pr_helper.slack.commands import register_commands
    register_commands(app, config, db_conn_fn, messenger)

    @app.event("message")
    def handle_message(event, client):
        channel_type = event.get("channel_type")
        text = event.get("text", "")
        user_id = event.get("user")
        thread_ts = event.get("thread_ts")
        channel = event.get("channel", "")

        if not user_id or not text:
            return

        match = _MUTE_RE.search(text)

        if channel_type == "im":
            # DMs are not supported for mute commands — redirect the user.
            if match:
                channel_name = config.slack.channel
                try:
                    client.chat_postMessage(
                        channel=user_id,
                        text=(
                            f"Mutes need to be issued in the PR thread or in {channel_name}. "
                            "DMs aren't monitored for commands."
                        ),
                    )
                except Exception:
                    logger.exception("Failed to send mute redirect DM to %s", user_id)
            return

        # Only process messages in the configured PR channel.
        pr_channel = _resolve_channel_id(config.slack.channel, client)
        if channel != pr_channel:
            return

        if not match:
            return

        amount = int(match.group(1))
        unit = match.group(2).lower().rstrip("s")  # "hour" or "day"

        conn = db_conn_fn()
        slack_row = conn.execute(
            "SELECT github_login FROM github_slack_map WHERE slack_user_id = ?",
            (user_id,),
        ).fetchone()
        if not slack_row:
            return
        github_login = slack_row["github_login"]

        now = datetime.now(timezone.utc)
        if unit == "hour":
            delta = timedelta(hours=amount)
        else:
            delta = timedelta(days=amount)

        muted_until = now + delta
        if not _is_work_time(muted_until, config):
            muted_until = next_work_start(config.work_hours, after=muted_until)

        resume_local = muted_until.astimezone(config.work_hours.tz)
        resume_str = resume_local.strftime("%A %-I:%M%p").replace(":00", "")

        if thread_ts:
            # Mute for the specific PR whose thread this is.
            pr = conn.execute(
                "SELECT * FROM prs WHERE slack_thread_ts = ? AND state = 'open'",
                (thread_ts,),
            ).fetchone()
            if not pr:
                return

            _apply_mute(conn, pr["id"], muted_until, scheduler)

            from pr_helper.slack.formatting import mute_acknowledgement
            try:
                client.chat_postMessage(
                    channel=channel,
                    thread_ts=thread_ts,
                    text=mute_acknowledgement(pr["number"], resume_str),
                )
            except Exception:
                logger.exception("Failed to post thread mute acknowledgement")

        else:
            # Channel-wide mute: affect all open PRs this user is responsible for.
            open_prs = conn.execute(
                "SELECT * FROM prs WHERE responsible_party = ? AND state = 'open'",
                (github_login,),
            ).fetchall()

            if not open_prs:
                return

            for pr in open_prs:
                _apply_mute(conn, pr["id"], muted_until, scheduler)

            try:
                client.chat_postMessage(
                    channel=channel,
                    text=f"Got it. All your PR reminders paused until {resume_str}.",
                )
            except Exception:
                logger.exception("Failed to post channel-wide mute acknowledgement")

    return app


def _apply_mute(conn, pr_id: str, muted_until: datetime, scheduler) -> None:
    """Persist muted_until and reschedule the idle check job."""
    queries.update_pr(conn, pr_id, muted_until=muted_until.isoformat())
    for job_id in (f"idle_check_{pr_id}", f"idle_reminder_{pr_id}"):
        try:
            scheduler.reschedule_job(job_id, trigger="date", run_date=muted_until)
        except Exception:
            pass  # Job may not exist yet; the check_idle job reads muted_until anyway


def _resolve_channel_id(channel_name_or_id: str, client) -> str:
    """
    Return the bare channel ID for a given channel name or ID.
    e.g. "#pr-reviews" → "C012AB3CD", "C012AB3CD" → "C012AB3CD".
    Result is cached on this function object after the first call.
    """
    if not hasattr(_resolve_channel_id, "_cache"):
        _resolve_channel_id._cache = {}

    key = channel_name_or_id
    if key in _resolve_channel_id._cache:
        return _resolve_channel_id._cache[key]

    # Already an ID (Slack channel IDs start with C, G, or D)
    if not channel_name_or_id.startswith("#"):
        _resolve_channel_id._cache[key] = channel_name_or_id
        return channel_name_or_id

    name = channel_name_or_id.lstrip("#")
    try:
        resp = client.conversations_list(limit=1000)
        for ch in resp.get("channels", []):
            if ch["name"] == name:
                _resolve_channel_id._cache[key] = ch["id"]
                return ch["id"]
    except Exception:
        logger.exception("Failed to resolve channel name %r to ID", channel_name_or_id)

    # Fall back to the raw value
    _resolve_channel_id._cache[key] = channel_name_or_id
    return channel_name_or_id


def _is_work_time(dt: datetime, config: AppConfig) -> bool:
    from pr_helper.services.work_hours import is_work_hours
    return is_work_hours(dt, config.work_hours)
