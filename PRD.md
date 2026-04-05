# PR Helper — Product Requirements Document

**Version:** 0.2  
**Status:** Draft  
**Audience:** Engineering (internal)

---

## 1. Overview

PR Helper is a self-hosted Slack bot that brings structure and visibility to the pull request review process. It connects to GitHub via webhooks and the GitHub REST API, persists state in a local database, and posts to Slack via the Bolt SDK. The bot is opinionated: every non-draft PR must have exactly one designated reviewer at any given time, and it actively enforces this with reminders.

---

## 2. Goals

- Ensure every PR has a clear, single owner on the review side at all times.
- Surface review status changes in Slack without requiring anyone to check GitHub.
- Reduce review latency by reminding responsible parties when a PR has been idle.
- Provide lightweight team-level metrics on review health, without per-person attribution.

### Non-goals (v1)

- Per-reviewer performance attribution or leaderboards.
- Auto-assignment of reviewers.
- Integration with project management tools (Jira, Linear, etc.).
- Support for GitLab or Bitbucket.

---

## 3. Definitions

| Term | Meaning |
|------|---------|
| **Publication** | The moment a PR transitions from draft to ready-for-review. |
| **Designated reviewer** | The single GitHub user currently assigned as reviewer on the PR. |
| **Responsible party** | Whoever currently holds the ball: the contributor (after changes requested) or the designated reviewer (while review is pending). |
| **Work hours** | Configurable per deployment. Default: Monday–Friday, 09:00–18:00 local time. |
| **PR thread** | The Slack message posted when a PR acquires a designated reviewer. All subsequent bot updates for that PR are replies in this thread. |

---

## 4. Core Constraints

- **One reviewer per PR at all times.** The bot treats any other state as a problem to be resolved.
- **No messages outside work hours**, unless debug mode is enabled. Events that occur outside work hours are queued and reported at the start of the next work day.
- **All PR-specific status updates happen in a single thread** per PR in a designated public channel.
- **All reminders (assignment enforcement, idle reminders) are delivered via DM** to the relevant party. The public PR thread is reserved for state changes only, keeping it clean and scannable.

---

## 5. Configuration

All configuration is via a YAML file at deploy time.

```yaml
slack:
  bot_token: "xoxb-..."
  channel: "#pr-reviews"         # Public channel for PR threads

github:
  webhook_secret: "..."
  token: "ghp_..."               # PAT with repo + pull_requests scope
  org: "tuesday-robotics"        # GitHub org or user to monitor
  repos: ["*"]                   # Glob list of repos to watch; * = all

work_hours:
  timezone: "America/New_York"
  start: "09:00"
  end: "18:00"
  days: [Mon, Tue, Wed, Thu, Fri]

thresholds:
  reviewer_assignment_grace_period_minutes: 20
  idle_reminder_interval_hours: 2
  idle_escalation_hours: 3       # Time before first idle reminder fires
```

Debug mode is enabled via a `--debug` CLI flag at startup rather than a config key. When active, work-hours restrictions are bypassed and verbose logging is enabled.

---

## 6. Feature Specification

### 6.1 Reviewer Assignment Enforcement

**Trigger:** A PR transitions from draft to ready-for-review.

**Behavior:**

1. Bot checks the PR's requested reviewers immediately on publication.
2. If exactly one reviewer is assigned, proceed to §6.2.
3. If zero or more-than-one reviewer is assigned, the bot enters **assignment pending** state:
   - DMs the PR author every hour during work hours with a reminder that includes:
     - PR title and link
     - Current list of requested reviewers (if any)
     - Clear instruction to assign exactly one reviewer
   - Continues until exactly one reviewer is assigned or the PR is converted back to draft.
4. If the PR is converted back to draft while in assignment pending state, the state clears silently — no further DMs, no public thread post.
5. Once exactly one reviewer is present, assignment pending state clears and §6.2 fires.

**DM format (zero reviewers):**
> ⚠️ **[repo] PR #42: "Add torque observer"** has no reviewer assigned.
> Please assign exactly one reviewer.
> → https://github.com/org/repo/pull/42

**DM format (multiple reviewers):**
> ⚠️ **[repo] PR #42: "Add torque observer"** has 3 reviewers assigned (@alice, @bob, @carol).
> Please reduce to exactly one.
> → https://github.com/org/repo/pull/42

---

### 6.2 Designated Reviewer Announcement

**Trigger:** A PR acquires exactly one requested reviewer (either at publication or after §6.1 resolves).

**Behavior:**

Bot posts a new message in the configured public channel. This message is the **PR thread root** — all future updates for this PR are replies to it.

**Message format:**
```
[repo] PR #42 — "Add torque observer"
Contributor: @sam
Designated reviewer: @alice
→ https://github.com/org/repo/pull/42
```

If the designated reviewer changes at any point, the bot replies to the PR thread:
```
Reviewer updated: @alice → @bob
```

---

### 6.3 Status Update Tracking

The bot listens for the following GitHub events and posts reply updates to the PR thread, @mentioning the party now responsible:

| GitHub Event | Bot action | Responsible party after |
|---|---|---|
| Review submitted: changes requested | Post update in thread | Contributor |
| Re-review requested (contributor pushes and requests re-review) | Post update in thread | Reviewer |
| Review submitted: approved | Post update in thread | Contributor (to merge) |
| PR merged | Post closing message (see §6.5) | — |
| PR closed without merge | Post closing message (see §6.5) | — |

**Example thread reply (changes requested):**
```
@sam — Changes requested by @alice.
Ball is in your court.
```

**Example thread reply (re-review requested):**
```
@alice — @sam has pushed changes and requested re-review.
```

---

### 6.4 Idle Reminders

**Trigger:** The responsible party has not taken action for `idle_escalation_hours` (default: 3 hours).

**Behavior:**

1. Bot DMs the responsible party directly. No message is posted to the public PR thread.
2. Repeats every `idle_reminder_interval_hours` (default: 2 hours) until state changes.
3. All reminder timing respects work hours — clock pauses outside work hours.

**DM format:**
```
Reminder: PR #42 "Add torque observer" is waiting on your review. No activity for 3h.
→ https://github.com/org/repo/pull/42
```

**Muting reminders:**

Mutes are issued publicly — either in the PR thread or in the configured PR channel. DM mute attempts are rejected with a redirect message.

| Where | Effect |
|---|---|
| Reply in a PR thread | Mutes reminders for that specific PR |
| Message in the PR channel (no thread) | Mutes all reminders for the sender across all their open PRs |

Syntax:
```
mute 4 hours
mute 1 day
```

The bot acknowledges in the same thread or channel and resumes reminders after the mute expires:
```
Got it. Reminders for PR #42 paused until Tuesday 9:00am.
```
```
Got it. All your PR reminders paused until Tuesday 9:00am.
```

If a mute command is sent via DM, the bot responds:
```
Mutes need to be issued in the PR thread or in #pr-reviews. DMs aren't monitored for commands.
```

Mutes are per-PR and reset when the responsible party changes. A channel-wide mute sets `muted_until` on every open PR the user is currently responsible for.

---

### 6.5 PR Closing Message

**Trigger:** PR is merged or closed.

**Behavior:**

Bot replies to the PR thread with a closing summary. The tone is celebratory for merges, neutral for closes without merge.

**Merged — message format:**

The closing message is celebratory. It includes a randomly selected congratulatory line naming both the contributor and reviewer, followed by the stats block.

Example congratulatory lines (pool to cycle through randomly):
- 🎉 `@sam and @alice are da GOATs!!!`
- 🚀 `Ship it! @sam and @alice absolutely cooked.`
- 🏆 `@alice reviewed, @sam delivered. Legends.`
- ✨ `That's what we call teamwork. @sam + @alice ftw!`
- 🔥 `@sam and @alice on fire. Another one bites the dust.`

Full message:
```
🎉 Merged! @sam and @alice are da GOATs!!!

Opened         Jan 12, 09:14
Merged         Jan 14, 16:02
Total time     2d 6h 48m

Breakdown
  Waiting on reviewer      14h 22m  (56%)
  Waiting on contributor   11h 26m  (44%)

Rounds of review: 2
```

**Closed without merge — message format:**
```
PR closed without merge.

Opened    Jan 12, 09:14
Closed    Jan 13, 11:30
```

**Time accounting rules:**

- Clock only runs during work hours (configurable). Time outside work hours is excluded from all reported durations.
- "Waiting on reviewer" = time elapsed while the designated reviewer holds the ball (from review request to review submission).
- "Waiting on contributor" = time elapsed while the contributor holds the ball (from changes-requested to re-review request, and from approval to merge).
- Time in assignment pending state (§6.1) is excluded from the breakdown but included in total time if desired (config flag: `include_assignment_pending_in_total`).

---

### 6.6 Daily Digest

**Trigger:** Configurable time, default 09:30 on work days.

**Behavior:**

Bot posts a standalone message (not in any PR thread) to the configured public channel.

**Message format:**
```
Good morning. Here's where things stand:

Open PRs            7
Avg time in review  4h 12m   (work hours, rolling 7 days)

Breakdown (rolling 7 days, closed PRs only)
  Avg waiting on reviewer      3h 08m
  Avg waiting on contributor   2h 54m

PRs currently waiting on review (longest first):
  · #38 "Fix IK solver" — waiting 1d 2h @alice
  · #41 "Add voice streaming" — waiting 6h @bob
  · #44 "Bump CycloneDDS" — waiting 1h @alice
```

Digest does not include per-person averages. Open PR list shows reviewer name for queue visibility only, not for comparison.

---

## 7. Slash Commands

| Command | Description |
|---|---|
| `/pr-status` | Posts current open PR list to the channel (same format as digest PR list section). |

---

## 8. Data Model

```
prs
  id                  TEXT PRIMARY KEY   (GitHub PR node ID)
  repo                TEXT
  number              INTEGER
  title               TEXT
  author_github       TEXT
  author_slack        TEXT
  state               TEXT               (draft | assignment_pending | open | merged | closed)
  published_at        DATETIME
  closed_at           DATETIME
  slack_thread_ts     TEXT               (root message timestamp for thread)
  designated_reviewer_github  TEXT
  designated_reviewer_slack   TEXT
  responsible_party   TEXT               (github login)
  responsible_since   DATETIME
  muted_until         DATETIME

review_rounds
  id                  INTEGER PRIMARY KEY
  pr_id               TEXT
  round_number        INTEGER
  review_requested_at DATETIME
  review_submitted_at DATETIME
  outcome             TEXT               (approved | changes_requested)

time_segments
  id                  INTEGER PRIMARY KEY
  pr_id               TEXT
  segment_type        TEXT               (waiting_on_reviewer | waiting_on_contributor)
  started_at          DATETIME
  ended_at            DATETIME

github_slack_map
  github_login        TEXT PRIMARY KEY
  slack_user_id       TEXT
```

---

## 9. GitHub ↔ Slack Identity Mapping

The bot maintains a mapping of GitHub login → Slack email address, provided in an admin-editable JSON file at deploy time. At startup the bot resolves each email to a Slack user ID via the `users.lookupByEmail` API and caches the result in the database. There is no OAuth flow in v1.

```json
{
  "sam": "sam@example.com",
  "alice": "alice@example.com"
}
```

If a GitHub user is not in the map, or if email resolution fails, the bot falls back to mentioning them by GitHub username in plain text (non-linking). Resolution failures are logged as warnings but do not prevent startup.

---

## 10. Infrastructure

| Component | Choice |
|---|---|
| Language | Python 3.11+ |
| Slack SDK | `slack-bolt` (Socket Mode for local dev, HTTP for prod) |
| GitHub events | GitHub webhooks → HTTP endpoint |
| Scheduler | APScheduler (in-process) |
| Database | SQLite (single file, sufficient for small–mid teams) |
| Deployment | Single Docker container, minimal deps |

The bot is stateless except for the SQLite file. No external dependencies required beyond Slack and GitHub credentials.

---

## 11. Out of Scope (v1)

- Web UI or dashboard
- Per-reviewer performance stats or leaderboards
- OOO / vacation awareness
- Auto-assignment of reviewers
- Support for PRs with no reviewer requirement (e.g., trivial/hotfix tracks)
- Multi-workspace Slack support
