"""
Shared pytest fixtures.
"""
import sqlite3
import pytest

from pr_helper.config.schema import AppConfig, SlackConfig, GitHubConfig, WorkHoursConfig, ThresholdsConfig
from pr_helper.db.migrations import run_migrations


@pytest.fixture
def work_hours_config():
    return WorkHoursConfig(
        timezone="America/New_York",
        start="09:00",
        end="18:00",
        days=["Mon", "Tue", "Wed", "Thu", "Fri"],
    )


@pytest.fixture
def app_config(work_hours_config):
    return AppConfig(
        slack=SlackConfig(
            bot_token="xoxb-test",
            app_token="xapp-test",
            channel="#pr-reviews",
            socket_mode=True,
        ),
        github=GitHubConfig(
            webhook_secret="test-secret",
            token="ghp-test",
            org="test-org",
            repos=["*"],
        ),
        work_hours=work_hours_config,
        thresholds=ThresholdsConfig(
            reviewer_assignment_grace_period_minutes=20,
            idle_reminder_interval_hours=2,
            idle_escalation_hours=3,
        ),
        debug=True,  # Bypass work-hours in tests
    )


@pytest.fixture
def db():
    """In-memory SQLite database for testing."""
    conn = sqlite3.connect(":memory:", detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    run_migrations(conn)
    return conn
