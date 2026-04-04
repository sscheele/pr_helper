from __future__ import annotations

from pydantic import BaseModel, Field, field_validator
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class SlackConfig(BaseModel):
    bot_token: str
    app_token: str = ""  # Required for Socket Mode only
    channel: str
    socket_mode: bool = True


class GitHubConfig(BaseModel):
    webhook_secret: str
    token: str
    org: str
    repos: list[str] = Field(default_factory=lambda: ["*"])


class WorkHoursConfig(BaseModel):
    timezone: str
    start: str  # "HH:MM"
    end: str    # "HH:MM"
    days: list[str]  # ["Mon", "Tue", ...]

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except ZoneInfoNotFoundError:
            raise ValueError(f"Unknown timezone: {v!r}")
        return v

    @field_validator("start", "end")
    @classmethod
    def validate_time(cls, v: str) -> str:
        parts = v.split(":")
        if len(parts) != 2:
            raise ValueError(f"Time must be HH:MM, got: {v!r}")
        h, m = int(parts[0]), int(parts[1])
        if not (0 <= h <= 23 and 0 <= m <= 59):
            raise ValueError(f"Invalid time: {v!r}")
        return v

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def start_hour(self) -> int:
        return int(self.start.split(":")[0])

    @property
    def start_minute(self) -> int:
        return int(self.start.split(":")[1])

    @property
    def end_hour(self) -> int:
        return int(self.end.split(":")[0])

    @property
    def end_minute(self) -> int:
        return int(self.end.split(":")[1])

    @property
    def day_names(self) -> set[str]:
        """Return normalized day abbreviations (Mon, Tue, Wed, Thu, Fri, Sat, Sun)."""
        mapping = {
            "monday": "Mon", "tuesday": "Tue", "wednesday": "Wed",
            "thursday": "Thu", "friday": "Fri", "saturday": "Sat", "sunday": "Sun",
            "mon": "Mon", "tue": "Tue", "wed": "Wed",
            "thu": "Thu", "fri": "Fri", "sat": "Sat", "sun": "Sun",
        }
        return {mapping[d.lower()] for d in self.days}


class ThresholdsConfig(BaseModel):
    reviewer_assignment_grace_period_minutes: int = 20
    idle_reminder_interval_hours: int = 2
    idle_escalation_hours: int = 3


class AppConfig(BaseModel):
    slack: SlackConfig
    github: GitHubConfig
    work_hours: WorkHoursConfig
    thresholds: ThresholdsConfig = Field(default_factory=ThresholdsConfig)
    include_assignment_pending_in_total: bool = False
    identity_map_path: str = "identity_map.json"
    db_path: str = "pr_helper.db"
    debug: bool = False  # Set via CLI flag, not config file
