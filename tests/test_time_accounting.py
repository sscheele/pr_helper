"""
Tests for work-hours-aware duration calculation.
"""
import pytest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from pr_helper.config.schema import WorkHoursConfig
from pr_helper.services.time_accounting import work_hours_duration, format_duration


NY = ZoneInfo("America/New_York")
UTC = timezone.utc


@pytest.fixture
def cfg():
    return WorkHoursConfig(
        timezone="America/New_York",
        start="09:00",
        end="18:00",
        days=["Mon", "Tue", "Wed", "Thu", "Fri"],
    )


def ny(year, month, day, hour, minute=0) -> datetime:
    """Create a timezone-aware datetime in Eastern time."""
    return datetime(year, month, day, hour, minute, tzinfo=NY)


class TestWorkHoursDuration:
    def test_same_day_inside_hours(self, cfg):
        start = ny(2024, 1, 15, 10)  # Mon 10:00
        end = ny(2024, 1, 15, 12)    # Mon 12:00
        result = work_hours_duration(start, end, cfg)
        assert result == timedelta(hours=2)

    def test_same_day_exactly_work_window(self, cfg):
        start = ny(2024, 1, 15, 9)   # Mon 09:00
        end = ny(2024, 1, 15, 18)    # Mon 18:00
        result = work_hours_duration(start, end, cfg)
        assert result == timedelta(hours=9)

    def test_start_before_work_hours(self, cfg):
        start = ny(2024, 1, 15, 7)   # Mon 07:00
        end = ny(2024, 1, 15, 11)    # Mon 11:00
        result = work_hours_duration(start, end, cfg)
        assert result == timedelta(hours=2)  # Only 09:00–11:00 counts

    def test_end_after_work_hours(self, cfg):
        start = ny(2024, 1, 15, 16)  # Mon 16:00
        end = ny(2024, 1, 15, 20)    # Mon 20:00
        result = work_hours_duration(start, end, cfg)
        assert result == timedelta(hours=2)  # Only 16:00–18:00 counts

    def test_entirely_outside_hours(self, cfg):
        start = ny(2024, 1, 15, 19)  # Mon 19:00
        end = ny(2024, 1, 15, 22)    # Mon 22:00
        result = work_hours_duration(start, end, cfg)
        assert result == timedelta(0)

    def test_spans_overnight(self, cfg):
        start = ny(2024, 1, 15, 16)  # Mon 16:00
        end = ny(2024, 1, 16, 11)    # Tue 11:00
        result = work_hours_duration(start, end, cfg)
        # Mon: 16:00–18:00 = 2h, Tue: 09:00–11:00 = 2h
        assert result == timedelta(hours=4)

    def test_spans_weekend(self, cfg):
        start = ny(2024, 1, 19, 16)  # Fri 16:00
        end = ny(2024, 1, 22, 11)    # Mon 11:00
        result = work_hours_duration(start, end, cfg)
        # Fri: 16:00–18:00 = 2h, Mon: 09:00–11:00 = 2h (weekend excluded)
        assert result == timedelta(hours=4)

    def test_end_before_start(self, cfg):
        start = ny(2024, 1, 15, 12)
        end = ny(2024, 1, 15, 10)
        result = work_hours_duration(start, end, cfg)
        assert result == timedelta(0)

    def test_same_time(self, cfg):
        dt = ny(2024, 1, 15, 10)
        result = work_hours_duration(dt, dt, cfg)
        assert result == timedelta(0)

    def test_full_week(self, cfg):
        start = ny(2024, 1, 15, 9)   # Mon 09:00
        end = ny(2024, 1, 19, 18)    # Fri 18:00
        result = work_hours_duration(start, end, cfg)
        assert result == timedelta(hours=45)  # 5 days × 9h

    def test_saturday_entirely_skipped(self, cfg):
        start = ny(2024, 1, 20, 9)   # Sat 09:00
        end = ny(2024, 1, 20, 18)    # Sat 18:00
        result = work_hours_duration(start, end, cfg)
        assert result == timedelta(0)


class TestFormatDuration:
    def test_zero(self):
        assert format_duration(timedelta(0)) == "0m"

    def test_minutes_only(self):
        assert format_duration(timedelta(minutes=45)) == "45m"

    def test_hours_and_minutes(self):
        assert format_duration(timedelta(hours=3, minutes=30)) == "3h 30m"

    def test_exact_hours(self):
        assert format_duration(timedelta(hours=5)) == "5h"

    def test_one_work_day(self):
        # 8 work hours = 1d
        assert format_duration(timedelta(hours=8)) == "1d"

    def test_one_day_plus(self):
        # 8h + 6h 48m = 1d 6h 48m
        assert format_duration(timedelta(hours=14, minutes=48)) == "1d 6h 48m"

    def test_two_days(self):
        # 16 work hours = 2d
        assert format_duration(timedelta(hours=16)) == "2d"

    def test_negative_treated_as_zero(self):
        assert format_duration(timedelta(seconds=-60)) == "0m"
