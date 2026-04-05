"""
Pure functions that build Slack message text/Block Kit payloads.
No DB access, no API calls — just formatting.
"""
from __future__ import annotations

import random
from datetime import datetime, timezone

from pr_helper.services.time_accounting import format_duration, parse_utc, work_hours_duration
from pr_helper.config.schema import WorkHoursConfig

# Pool of congratulatory lines for merged PRs
_MERGE_CONGRATS = [
    "🎉 {author} and {reviewer} are da GOATs!!!",
    "🚀 Ship it! {author} and {reviewer} absolutely cooked.",
    "🏆 {reviewer} reviewed, {author} delivered. Legends.",
    "✨ That's what we call teamwork. {author} + {reviewer} ftw!",
    "🔥 {author} and {reviewer} on fire. Another one bites the dust.",
]


def pr_thread_announcement(
    repo: str,
    number: int,
    title: str,
    author_mention: str,
    reviewer_mention: str,
    pr_url: str,
) -> str:
    return (
        f"*[{repo}] PR #{number} — \"{title}\"*\n"
        f"Contributor: {author_mention}\n"
        f"Designated reviewer: {reviewer_mention}\n"
        f"→ {pr_url}"
    )


def reviewer_updated(old_mention: str, new_mention: str) -> str:
    return f"Reviewer updated: {old_mention} → {new_mention}"


def changes_requested(author_mention: str, reviewer_mention: str) -> str:
    return (
        f"{author_mention} — Changes requested by {reviewer_mention}.\n"
        "Ball is in your court."
    )


def re_review_requested(reviewer_mention: str, author_mention: str) -> str:
    return f"{reviewer_mention} — {author_mention} has pushed changes and requested re-review."


def approved(author_mention: str, reviewer_mention: str) -> str:
    return (
        f"{author_mention} — {reviewer_mention} has approved this PR.\n"
        "Ready to merge when you are."
    )


def pr_merged(
    author_mention: str,
    reviewer_mention: str,
    opened_at_str: str,
    closed_at_str: str,
    segments: list[dict],  # list of {"type": str, "duration": timedelta}
    round_count: int,
    cfg: WorkHoursConfig,
) -> str:
    congrats_template = random.choice(_MERGE_CONGRATS)
    congrats = congrats_template.format(author=author_mention, reviewer=reviewer_mention)

    opened_at = parse_utc(opened_at_str)
    closed_at = parse_utc(closed_at_str)

    total_work = work_hours_duration(opened_at, closed_at, cfg)
    total_str = format_duration(total_work)

    # Breakdown
    reviewer_time = sum(
        (s["duration"] for s in segments if s["type"] == "waiting_on_reviewer"),
        start=total_work.__class__(0),
    )
    contributor_time = sum(
        (s["duration"] for s in segments if s["type"] == "waiting_on_contributor"),
        start=total_work.__class__(0),
    )

    total_breakdown = reviewer_time + contributor_time
    rev_pct = int(reviewer_time / total_breakdown * 100) if total_breakdown.total_seconds() > 0 else 0
    con_pct = 100 - rev_pct

    opened_fmt = _fmt_datetime(opened_at, cfg)
    closed_fmt = _fmt_datetime(closed_at, cfg)

    return (
        f"{congrats}\n"
        f"\n"
        f"Opened         {opened_fmt}\n"
        f"Merged         {closed_fmt}\n"
        f"Total time     {total_str}\n"
        f"\n"
        f"Breakdown\n"
        f"  Waiting on reviewer      {format_duration(reviewer_time)}  ({rev_pct}%)\n"
        f"  Waiting on contributor   {format_duration(contributor_time)}  ({con_pct}%)\n"
        f"\n"
        f"Rounds of review: {round_count}"
    )


def pr_closed_without_merge(
    opened_at_str: str,
    closed_at_str: str,
    cfg: WorkHoursConfig,
) -> str:
    opened_at = parse_utc(opened_at_str)
    closed_at = parse_utc(closed_at_str)
    return (
        f"PR closed without merge.\n"
        f"\n"
        f"Opened    {_fmt_datetime(opened_at, cfg)}\n"
        f"Closed    {_fmt_datetime(closed_at, cfg)}"
    )


def assignment_pending_dm_zero(repo: str, number: int, title: str, pr_url: str) -> str:
    return (
        f"⚠️ *[{repo}] PR #{number}: \"{title}\"* has no reviewer assigned.\n"
        f"Please assign exactly one reviewer.\n"
        f"→ {pr_url}"
    )


def assignment_pending_dm_many(
    repo: str, number: int, title: str, pr_url: str,
    reviewer_mentions: list[str] | None = None,
    count: int | None = None,
) -> str:
    if count is None:
        count = len(reviewer_mentions or [])
    reviewers_str = f" ({', '.join(reviewer_mentions)})" if reviewer_mentions else ""
    return (
        f"⚠️ *[{repo}] PR #{number}: \"{title}\"* has {count} reviewers assigned{reviewers_str}.\n"
        f"Please reduce to exactly one.\n"
        f"→ {pr_url}"
    )


def idle_reminder_dm(
    number: int,
    title: str,
    pr_url: str,
    idle_hours: int,
) -> str:
    return (
        f"Reminder: PR #{number} \"{title}\" is waiting on your review. "
        f"No activity for {idle_hours}h.\n"
        f"→ {pr_url}"
    )


def mute_acknowledgement(number: int, resume_str: str) -> str:
    return f"Got it. Reminders for PR #{number} paused until {resume_str}."


def daily_digest(
    open_prs: list[dict],  # [{"number", "title", "reviewer_mention", "waiting_duration"}]
    avg_review_time_str: str,
    avg_reviewer_wait_str: str,
    avg_contributor_wait_str: str,
) -> str:
    lines = [
        "Good morning. Here's where things stand:",
        "",
        f"Open PRs            {len(open_prs)}",
        f"Avg time in review  {avg_review_time_str}   (work hours, rolling 7 days)",
        "",
        "Breakdown (rolling 7 days, closed PRs only)",
        f"  Avg waiting on reviewer      {avg_reviewer_wait_str}",
        f"  Avg waiting on contributor   {avg_contributor_wait_str}",
    ]

    if open_prs:
        lines.append("")
        lines.append("PRs currently waiting on review (longest first):")
        for pr in open_prs:
            lines.append(
                f"  · #{pr['number']} \"{pr['title']}\" "
                f"— waiting {pr['waiting_duration']} {pr['reviewer_mention']}"
            )

    return "\n".join(lines)


def pr_status_list(open_prs: list[dict]) -> str:
    if not open_prs:
        return "No PRs currently waiting on review."

    lines = ["PRs currently waiting on review (longest first):"]
    for pr in open_prs:
        lines.append(
            f"  · #{pr['number']} \"{pr['title']}\" "
            f"— waiting {pr['waiting_duration']} {pr['reviewer_mention']}"
        )
    return "\n".join(lines)


def _fmt_datetime(dt: datetime, cfg: WorkHoursConfig) -> str:
    local = dt.astimezone(cfg.tz)
    return local.strftime("%b %-d, %H:%M")
