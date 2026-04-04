"""
All scheduled job functions. Must be importable at module level
(no closures or lambdas) so APScheduler can reference them by path.

All job functions access the global app context via module-level
references set at startup by app.py.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

# Set by app.py at startup
_config = None
_db_conn_fn = None
_messenger = None
_scheduler = None
_identity_map: dict = {}


def init_jobs(config, db_conn_fn, messenger, scheduler, identity_map):
    global _config, _db_conn_fn, _messenger, _scheduler, _identity_map
    _config = config
    _db_conn_fn = db_conn_fn
    _messenger = messenger
    _scheduler = scheduler
    _identity_map = identity_map


# ---------------------------------------------------------------------------
# Assignment enforcement jobs
# ---------------------------------------------------------------------------

def job_check_assignment(pr_id: str) -> None:
    """
    Fired once after the grace period. If still in assignment_pending,
    start recurring assignment reminder DMs.
    """
    from pr_helper.db import queries

    conn = _db_conn_fn()
    pr = queries.get_pr(conn, pr_id)
    if pr is None or pr["state"] != "assignment_pending":
        return

    logger.info("PR %s still in assignment_pending — starting reminder DMs", pr_id)

    # Send first DM immediately
    _send_assignment_reminder_dm(pr, conn)

    # Schedule recurring hourly reminders
    job_id = f"assignment_reminder_{pr_id}"
    _scheduler.add_job(
        job_send_assignment_reminder,
        trigger="interval",
        hours=1,
        id=job_id,
        replace_existing=True,
        kwargs={"pr_id": pr_id},
    )


def job_send_assignment_reminder(pr_id: str) -> None:
    """Recurring hourly DM to PR author when reviewer count is wrong."""
    from pr_helper.db import queries

    conn = _db_conn_fn()
    pr = queries.get_pr(conn, pr_id)
    if pr is None or pr["state"] != "assignment_pending":
        # PR resolved — remove this job
        try:
            _scheduler.remove_job(f"assignment_reminder_{pr_id}")
        except Exception:
            pass
        return

    _send_assignment_reminder_dm(pr, conn)


def _send_assignment_reminder_dm(pr, conn) -> None:
    from pr_helper.db import queries as q
    from pr_helper.services.identity import slack_mention
    from pr_helper.slack.formatting import (
        assignment_pending_dm_zero,
        assignment_pending_dm_many,
    )

    author_slack = pr["author_slack"]
    if not author_slack:
        logger.warning("No Slack ID for author of PR %s — skipping DM", pr["id"])
        return

    # Fetch current reviewers from DB (best effort — we may not have live data here)
    # The stored designated_reviewer_github field holds the last known reviewer
    # but we don't track multiple pending reviewers. Use the event payload info
    # that was saved. For simplicity, we check the designated_reviewer_github field.
    # In a production system you'd re-fetch from GitHub API here.
    reviewer_github = pr["designated_reviewer_github"]
    if reviewer_github:
        reviewer_mention = slack_mention(reviewer_github, conn, _identity_map)
        text = assignment_pending_dm_many(
            pr["repo"], pr["number"], pr["title"], _make_pr_url(pr),
            reviewer_mentions=[reviewer_mention],
        )
    else:
        text = assignment_pending_dm_zero(
            pr["repo"], pr["number"], pr["title"], _make_pr_url(pr)
        )

    _messenger.send_dm(author_slack, text)


# ---------------------------------------------------------------------------
# Idle reminder jobs
# ---------------------------------------------------------------------------

def job_check_idle(pr_id: str) -> None:
    """
    Fired after idle_escalation_hours. If still idle, send first reminder
    and schedule recurring reminders.
    """
    from pr_helper.db import queries

    conn = _db_conn_fn()
    pr = queries.get_pr(conn, pr_id)
    if pr is None or pr["state"] != "open":
        return

    # Check mute
    if pr["muted_until"]:
        from pr_helper.services.time_accounting import parse_utc
        muted_until = parse_utc(pr["muted_until"])
        if datetime.now(timezone.utc) < muted_until:
            # Still muted — reschedule at mute expiry
            _scheduler.add_job(
                job_check_idle,
                trigger="date",
                run_date=muted_until,
                id=f"idle_check_{pr_id}",
                replace_existing=True,
                kwargs={"pr_id": pr_id},
            )
            return

    logger.info("PR %s idle — sending first reminder", pr_id)
    _send_idle_dm(pr, conn)

    # Schedule recurring idle reminders
    job_id = f"idle_reminder_{pr_id}"
    interval_hours = _config.thresholds.idle_reminder_interval_hours
    _scheduler.add_job(
        job_send_idle_reminder,
        trigger="interval",
        hours=interval_hours,
        id=job_id,
        replace_existing=True,
        kwargs={"pr_id": pr_id},
    )


def job_send_idle_reminder(pr_id: str) -> None:
    """Recurring idle reminder DM to responsible party."""
    from pr_helper.db import queries

    conn = _db_conn_fn()
    pr = queries.get_pr(conn, pr_id)
    if pr is None or pr["state"] != "open":
        try:
            _scheduler.remove_job(f"idle_reminder_{pr_id}")
        except Exception:
            pass
        return

    # Check mute
    if pr["muted_until"]:
        from pr_helper.services.time_accounting import parse_utc
        muted_until = parse_utc(pr["muted_until"])
        if datetime.now(timezone.utc) < muted_until:
            return  # Still muted — will be rescheduled by mute handler

    _send_idle_dm(pr, conn)


def _send_idle_dm(pr, conn) -> None:
    from pr_helper.services.identity import github_to_slack
    from pr_helper.slack.formatting import idle_reminder_dm

    responsible_login = pr["responsible_party"]
    if not responsible_login:
        return

    responsible_slack = github_to_slack(responsible_login, conn, _identity_map)
    if not responsible_slack:
        logger.warning("No Slack ID for @%s — skipping idle DM", responsible_login)
        return

    idle_hours = _config.thresholds.idle_escalation_hours
    text = idle_reminder_dm(
        pr["number"], pr["title"], _make_pr_url(pr), idle_hours
    )
    _messenger.send_dm(responsible_slack, text)


# ---------------------------------------------------------------------------
# Daily digest job
# ---------------------------------------------------------------------------

def job_daily_digest() -> None:
    """Post the daily digest to the configured channel."""
    from pr_helper.handlers.digest import build_and_send_digest
    build_and_send_digest(_config, _db_conn_fn, _messenger)


# ---------------------------------------------------------------------------
# Queue drain job
# ---------------------------------------------------------------------------

def job_drain_queue() -> None:
    """Drain queued messages at start of work hours."""
    _messenger.drain_queue()


# ---------------------------------------------------------------------------
# Scheduling helpers (called by handlers)
# ---------------------------------------------------------------------------

def schedule_assignment_check(scheduler, pr_id: str, config) -> None:
    """Schedule the initial assignment check after the grace period."""
    delay_minutes = config.thresholds.reviewer_assignment_grace_period_minutes
    run_at = datetime.now(timezone.utc) + timedelta(minutes=delay_minutes)
    scheduler.add_job(
        job_check_assignment,
        trigger="date",
        run_date=run_at,
        id=f"assignment_check_{pr_id}",
        replace_existing=True,
        kwargs={"pr_id": pr_id},
    )
    logger.debug("Scheduled assignment check for PR %s at %s", pr_id, run_at)


def schedule_idle_check(scheduler, pr_id: str, config) -> None:
    """Schedule the first idle check after idle_escalation_hours."""
    delay_hours = config.thresholds.idle_escalation_hours
    run_at = datetime.now(timezone.utc) + timedelta(hours=delay_hours)
    scheduler.add_job(
        job_check_idle,
        trigger="date",
        run_date=run_at,
        id=f"idle_check_{pr_id}",
        replace_existing=True,
        kwargs={"pr_id": pr_id},
    )
    logger.debug("Scheduled idle check for PR %s at %s", pr_id, run_at)


# ---------------------------------------------------------------------------
# Startup: rehydrate jobs for open PRs
# ---------------------------------------------------------------------------

def rehydrate_jobs(config, db_conn_fn, scheduler) -> None:
    """
    On startup, reschedule jobs for any PRs that are still open.
    Calculates remaining time from responsible_since + thresholds.
    """
    from pr_helper.db import queries
    from pr_helper.services.time_accounting import parse_utc

    conn = db_conn_fn()
    open_prs = queries.get_open_prs(conn)
    now = datetime.now(timezone.utc)

    logger.info("Rehydrating jobs for %d open PRs", len(open_prs))

    for pr in open_prs:
        pr_id = pr["id"]

        if pr["state"] == "assignment_pending":
            # Reschedule assignment check/reminder
            schedule_assignment_check(scheduler, pr_id, config)

        elif pr["state"] == "open":
            responsible_since = parse_utc(pr["responsible_since"]) if pr["responsible_since"] else now
            idle_escalation = timedelta(hours=config.thresholds.idle_escalation_hours)
            first_reminder_at = responsible_since + idle_escalation

            muted_until = None
            if pr["muted_until"]:
                muted_until = parse_utc(pr["muted_until"])

            if muted_until and now < muted_until:
                # Muted — schedule to check at mute expiry
                run_at = muted_until
            elif first_reminder_at > now:
                # Escalation hasn't fired yet
                run_at = first_reminder_at
            else:
                # Overdue — fire immediately
                run_at = now + timedelta(seconds=10)

            scheduler.add_job(
                job_check_idle,
                trigger="date",
                run_date=run_at,
                id=f"idle_check_{pr_id}",
                replace_existing=True,
                kwargs={"pr_id": pr_id},
            )


def _make_pr_url(pr) -> str:
    """Reconstruct a GitHub PR URL from stored fields."""
    # Format: https://github.com/{repo}/pull/{number}
    return f"https://github.com/{pr['repo']}/pull/{pr['number']}"


# ---------------------------------------------------------------------------
# Scheduled digest + drain setup
# ---------------------------------------------------------------------------

def schedule_recurring_jobs(config, scheduler) -> None:
    """Add the cron jobs that run on a fixed schedule."""
    tz = config.work_hours.tz

    # Daily digest at 09:30 on work days
    day_of_week = ",".join(d.lower()[:3] for d in config.work_hours.days)
    scheduler.add_job(
        job_daily_digest,
        trigger="cron",
        day_of_week=day_of_week,
        hour=9,
        minute=30,
        timezone=tz,
        id="daily_digest",
        replace_existing=True,
    )

    # Queue drain at start of work hours each work day
    start_h, start_m = config.work_hours.start_hour, config.work_hours.start_minute
    scheduler.add_job(
        job_drain_queue,
        trigger="cron",
        day_of_week=day_of_week,
        hour=start_h,
        minute=start_m,
        timezone=tz,
        id="drain_queue",
        replace_existing=True,
    )
