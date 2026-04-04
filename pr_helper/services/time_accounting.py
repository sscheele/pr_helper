"""
Work-hours-aware duration calculation.
All datetimes are stored as UTC ISO strings in the DB and converted
to the configured timezone only for math.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from pr_helper.config.schema import WorkHoursConfig

# Weekday name → Python weekday number (Monday=0)
_DAY_TO_WEEKDAY = {
    "Mon": 0, "Tue": 1, "Wed": 2, "Thu": 3,
    "Fri": 4, "Sat": 5, "Sun": 6,
}


def work_hours_duration(
    start: datetime,
    end: datetime,
    cfg: WorkHoursConfig,
) -> timedelta:
    """
    Compute elapsed work time between start and end.
    Only time falling within configured work hours and work days is counted.
    Both datetimes should be timezone-aware.
    """
    if end <= start:
        return timedelta(0)

    tz = cfg.tz
    start_local = start.astimezone(tz)
    end_local = end.astimezone(tz)

    work_start_time = time(cfg.start_hour, cfg.start_minute)
    work_end_time = time(cfg.end_hour, cfg.end_minute)
    work_day_weekdays = {_DAY_TO_WEEKDAY[d] for d in cfg.day_names}

    total = timedelta(0)

    # Iterate day by day from start_local.date() to end_local.date()
    current_date = start_local.date()
    end_date = end_local.date()

    while current_date <= end_date:
        if current_date.weekday() in work_day_weekdays:
            # Work window for this day (in local tz)
            day_work_start = datetime.combine(current_date, work_start_time, tzinfo=tz)
            day_work_end = datetime.combine(current_date, work_end_time, tzinfo=tz)

            # Clamp to [start_local, end_local]
            window_start = max(start_local, day_work_start)
            window_end = min(end_local, day_work_end)

            if window_end > window_start:
                total += window_end - window_start

        current_date += timedelta(days=1)

    return total


def format_duration(td: timedelta) -> str:
    """
    Format a timedelta as work-hours duration string.
    Uses 8-hour work days: "2d 6h 48m"
    Sub-minute durations show as "0m".
    """
    total_seconds = int(td.total_seconds())
    if total_seconds <= 0:
        return "0m"

    work_day_seconds = 8 * 3600
    days = total_seconds // work_day_seconds
    remainder = total_seconds % work_day_seconds
    hours = remainder // 3600
    minutes = (remainder % 3600) // 60

    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes or not parts:
        parts.append(f"{minutes}m")

    return " ".join(parts)


def parse_utc(iso_str: str) -> datetime:
    """Parse an ISO8601 UTC string into a timezone-aware datetime."""
    dt = datetime.fromisoformat(iso_str)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)
