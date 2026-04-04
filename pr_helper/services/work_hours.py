"""
Work-hours gating: determines if the current time is within configured
work hours, and provides a maybe_send() function that either sends
immediately or queues for later delivery.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable

from pr_helper.config.schema import WorkHoursConfig

logger = logging.getLogger(__name__)

# Weekday name → Python weekday number (Monday=0)
_DAY_TO_WEEKDAY = {
    "Mon": 0, "Tue": 1, "Wed": 2, "Thu": 3,
    "Fri": 4, "Sat": 5, "Sun": 6,
}


def is_work_hours(dt: datetime, cfg: WorkHoursConfig) -> bool:
    """
    Return True if dt falls within configured work hours.
    dt must be timezone-aware; it will be converted to cfg.tz for comparison.
    """
    local_dt = dt.astimezone(cfg.tz)
    weekday_name = local_dt.strftime("%a")  # "Mon", "Tue", ...
    if weekday_name not in cfg.day_names:
        return False
    work_start = time(cfg.start_hour, cfg.start_minute)
    work_end = time(cfg.end_hour, cfg.end_minute)
    local_time = local_dt.time()
    return work_start <= local_time < work_end


def next_work_start(cfg: WorkHoursConfig, after: datetime | None = None) -> datetime:
    """
    Return the next work-hours start datetime (timezone-aware, in cfg.tz)
    that is strictly after `after` (default: now).
    """
    if after is None:
        after = datetime.now(timezone.utc)

    local_after = after.astimezone(cfg.tz)
    tz = cfg.tz
    work_start_time = time(cfg.start_hour, cfg.start_minute)
    work_end_time = time(cfg.end_hour, cfg.end_minute)

    # Check today first: if we're before end of work today and today is a work day
    candidate = local_after.replace(
        hour=cfg.start_hour, minute=cfg.start_minute, second=0, microsecond=0
    )

    for _ in range(14):  # safety limit: max 2 weeks to find a work day
        weekday_name = candidate.strftime("%a")
        if weekday_name in cfg.day_names:
            # candidate is the work-start for this day
            # only valid if it's strictly after `after`
            if candidate > local_after:
                return candidate
            # if after is during work hours today, return next day
            if local_after.time() < work_end_time:
                # We're inside work hours right now — next start is tomorrow
                pass
        candidate = (candidate + timedelta(days=1)).replace(
            hour=cfg.start_hour, minute=cfg.start_minute, second=0, microsecond=0
        )

    raise RuntimeError("Could not find next work start within 14 days")


def maybe_send(
    cfg: WorkHoursConfig,
    debug: bool,
    send_fn: Callable[[], None],
    queue_fn: Callable[[], None],
) -> None:
    """
    If within work hours (or debug mode), call send_fn() immediately.
    Otherwise call queue_fn() to persist the message for later delivery.
    """
    now = datetime.now(timezone.utc)
    if debug or is_work_hours(now, cfg):
        send_fn()
    else:
        queue_fn()
