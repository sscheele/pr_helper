"""
Tests for work-hours detection and next_work_start calculation.
"""
import pytest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from freezegun import freeze_time

from pr_helper.config.schema import WorkHoursConfig
from pr_helper.services.work_hours import is_work_hours, next_work_start


NY = ZoneInfo("America/New_York")


@pytest.fixture
def cfg():
    return WorkHoursConfig(
        timezone="America/New_York",
        start="09:00",
        end="18:00",
        days=["Mon", "Tue", "Wed", "Thu", "Fri"],
    )


# ---------------------------------------------------------------------------
# is_work_hours
# ---------------------------------------------------------------------------

class TestIsWorkHours:
    def test_weekday_inside_hours(self, cfg):
        # Monday 10:00 ET = 15:00 UTC
        dt = datetime(2024, 1, 15, 15, 0, tzinfo=timezone.utc)  # Monday
        assert is_work_hours(dt, cfg) is True

    def test_weekday_before_start(self, cfg):
        # Monday 08:00 ET = 13:00 UTC
        dt = datetime(2024, 1, 15, 13, 0, tzinfo=timezone.utc)
        assert is_work_hours(dt, cfg) is False

    def test_weekday_after_end(self, cfg):
        # Monday 18:01 ET = 23:01 UTC
        dt = datetime(2024, 1, 15, 23, 1, tzinfo=timezone.utc)
        assert is_work_hours(dt, cfg) is False

    def test_weekday_exactly_at_start(self, cfg):
        # Monday 09:00 ET = 14:00 UTC
        dt = datetime(2024, 1, 15, 14, 0, tzinfo=timezone.utc)
        assert is_work_hours(dt, cfg) is True

    def test_weekday_exactly_at_end(self, cfg):
        # Monday 18:00 ET = 23:00 UTC — end is exclusive
        dt = datetime(2024, 1, 15, 23, 0, tzinfo=timezone.utc)
        assert is_work_hours(dt, cfg) is False

    def test_saturday(self, cfg):
        # Saturday 10:00 ET
        dt = datetime(2024, 1, 20, 15, 0, tzinfo=timezone.utc)
        assert is_work_hours(dt, cfg) is False

    def test_sunday(self, cfg):
        # Sunday 12:00 ET
        dt = datetime(2024, 1, 21, 17, 0, tzinfo=timezone.utc)
        assert is_work_hours(dt, cfg) is False


# ---------------------------------------------------------------------------
# next_work_start
# ---------------------------------------------------------------------------

class TestNextWorkStart:
    def test_during_work_hours_returns_tomorrow(self, cfg):
        # Monday 10:00 ET — already in work hours, next start is Tuesday 09:00
        after = datetime(2024, 1, 15, 15, 0, tzinfo=timezone.utc)  # Monday 10:00 ET
        result = next_work_start(cfg, after=after)
        # Should be Tuesday 09:00 ET
        assert result.weekday() == 1  # Tuesday
        assert result.hour == 9
        assert result.minute == 0

    def test_evening_returns_next_morning(self, cfg):
        # Monday 20:00 ET — after work, next start is Tuesday 09:00
        after = datetime(2024, 1, 16, 1, 0, tzinfo=timezone.utc)  # Monday 20:00 ET
        result = next_work_start(cfg, after=after)
        assert result.weekday() == 1  # Tuesday
        assert result.hour == 9

    def test_friday_evening_returns_monday(self, cfg):
        # Friday Jan 19 19:00 ET = Jan 20 00:00 UTC (EST is UTC-5)
        after = datetime(2024, 1, 20, 0, 0, tzinfo=timezone.utc)  # Friday 19:00 ET
        result = next_work_start(cfg, after=after)
        assert result.weekday() == 0  # Monday
        assert result.hour == 9

    def test_saturday_returns_monday(self, cfg):
        # Saturday 12:00 ET
        after = datetime(2024, 1, 20, 17, 0, tzinfo=timezone.utc)
        result = next_work_start(cfg, after=after)
        assert result.weekday() == 0  # Monday

    def test_before_work_hours_today(self, cfg):
        # Monday 07:00 ET — before work, next start is today 09:00
        after = datetime(2024, 1, 15, 12, 0, tzinfo=timezone.utc)  # Monday 07:00 ET
        result = next_work_start(cfg, after=after)
        assert result.weekday() == 0  # Monday
        assert result.hour == 9
