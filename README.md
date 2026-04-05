# PR Helper

A self-hosted Slack bot that brings structure and visibility to pull request reviews. Every non-draft PR gets exactly one designated reviewer, idle reminders go out automatically, and a daily digest keeps the team oriented — all in a single Slack channel thread per PR.

## Features

- **Reviewer enforcement** — DMs the author if a PR has zero or multiple reviewers assigned
- **PR threads** — one Slack thread per PR in a configured channel; all status updates go there
- **Status tracking** — posts to the thread on changes requested, re-review, approval, merge, and close
- **Idle reminders** — DMs the responsible party when a PR goes quiet; supports muting via DM reply
- **Daily digest** — morning summary of open PRs and rolling 7-day review health stats
- **Work-hours aware** — all messages respect configured work hours; events outside hours are queued and sent at the start of the next work day
- **`/pr-status` slash command** — current open PR queue on demand

---

## Setup

### 1. Clone and install

Requires [uv](https://docs.astral.sh/uv/getting-started/installation/).

```bash
git clone <repo-url>
cd pr_helper
uv sync
```

### 2. Create your config files

```bash
cp config.example.yaml config.yaml
cp identity_map.example.json identity_map.json
cp .env.example .env
```

Fill in `.env` with your secrets (see below), then edit `config.yaml` for your org, channel, work hours, and thresholds. Edit `identity_map.json` to map GitHub logins to Slack user IDs.

---

## Credentials

### Slack

#### Create a Slack App

1. Go to [api.slack.com/apps](https://api.slack.com/apps) and click **Create New App → From scratch**.
2. Name it (e.g. "PR Helper") and pick your workspace.

#### Bot Token Scopes

Under **OAuth & Permissions → Scopes → Bot Token Scopes**, add:

| Scope | Why |
|---|---|
| `chat:write` | Post messages to channels and threads |
| `im:write` | Send DMs to users (idle reminders, assignment reminders) |
| `commands` | Register and respond to slash commands |
| `channels:history` | Read messages in public channels (for mute commands in the PR channel) |
| `channels:read` | Resolve channel name → ID on startup (only needed if `channel` is set as `#name` rather than a raw ID) |
| `users:read` | Required base scope for user lookups |
| `users:read.email` | Resolve Slack email addresses to user IDs at startup |
| `im:history` | Read DMs so the bot can respond to misdirected mute attempts |
| `im:read` | List DMs (needed alongside `im:history`) |

#### Install the app

Under **OAuth & Permissions**, click **Install to Workspace**. Copy the **Bot User OAuth Token** (starts with `xoxb-`) — this is your `SLACK_BOT_TOKEN`.

#### Socket Mode (for local dev)

If you're running locally without a public URL:

1. Under **Socket Mode**, enable it.
2. Under **Basic Information → App-Level Tokens**, click **Generate Token and Scopes**, add the `connections:write` scope, and generate. Copy the token (starts with `xapp-`) — this is your `SLACK_APP_TOKEN`.

Set `socket_mode: true` in `config.yaml` when using this.

#### HTTP Mode (for production)

Set `socket_mode: false` in `config.yaml`. Configure your server's public URL as the **Request URL** under **Event Subscriptions** and **Slash Commands** (e.g. `https://your-domain.com/slack/events`).

#### Event Subscriptions

Under **Event Subscriptions**, enable events and subscribe to these **Bot Events**:

| Event | Why |
|---|---|
| `message.channels` | Receive messages in the PR channel (for mute commands in-channel or in a PR thread) |
| `message.im` | Receive DMs so the bot can redirect misdirected mute attempts |

#### Slash Commands

Under **Slash Commands**, create:

| Command | Request URL | Description |
|---|---|---|
| `/pr-status` | `https://your-domain.com/slack/events` | Show current open PR queue |

For Socket Mode, the request URL can be any valid URL during setup — Slack won't actually call it.

#### Find the right email address

The email in `identity_map.json` must match what's on the person's Slack profile (not necessarily their GitHub email). To check: in Slack, click their profile — the email shown there is the one to use.

---

### GitHub

#### Personal Access Token (PAT)

1. Go to [github.com/settings/tokens](https://github.com/settings/tokens) (or **Settings → Developer settings → Personal access tokens**).
2. Click **Generate new token (classic)**.
3. Give it a descriptive name (e.g. "pr-helper-bot").
4. Select these scopes:

| Scope | Why |
|---|---|
| `repo` | Read PR data and reviewer info |
| `read:org` | Required if monitoring an org (not just personal repos) |

5. Copy the token (starts with `ghp_`) — this is your `GITHUB_TOKEN`.

> **Fine-grained tokens:** If you prefer a fine-grained PAT, grant **Read** access to **Pull requests** and **Metadata** on the target repositories.

#### Webhook

1. Go to your repo (or org) **Settings → Webhooks → Add webhook**.
2. Set:
   - **Payload URL**: `https://your-domain.com/webhook`
   - **Content type**: `application/json`
   - **Secret**: generate a random string (e.g. `openssl rand -hex 32`) — this is your `GITHUB_WEBHOOK_SECRET`
3. Under **Which events?**, select **Let me select individual events** and enable:

| Event | Why |
|---|---|
| Pull requests | PR opened, closed, converted to draft, reviewer changes |
| Pull request reviews | Review submitted (approved, changes requested) |

4. Make sure **Active** is checked and save.

> For org-level webhooks, go to your org **Settings → Webhooks** instead of the repo settings. This covers all repos in the org so you don't need to add webhooks per-repo.

---

## Configuration reference

### `.env`

```env
SLACK_BOT_TOKEN=xoxb-...
SLACK_APP_TOKEN=xapp-...        # Only needed for Socket Mode
GITHUB_WEBHOOK_SECRET=...
GITHUB_TOKEN=ghp_...
```

### `config.yaml`

```yaml
slack:
  bot_token: "${SLACK_BOT_TOKEN}"
  app_token: "${SLACK_APP_TOKEN}"   # Socket Mode only
  channel: "#pr-reviews"            # Must be a channel the bot is invited to
  socket_mode: true                 # true = Socket Mode (dev), false = HTTP (prod)

github:
  webhook_secret: "${GITHUB_WEBHOOK_SECRET}"
  token: "${GITHUB_TOKEN}"
  org: "your-org"
  repos: ["*"]                      # "*" = all repos, or list specific ones

work_hours:
  timezone: "America/New_York"      # Any IANA timezone name
  start: "09:00"
  end: "18:00"
  days: [Mon, Tue, Wed, Thu, Fri]

thresholds:
  reviewer_assignment_grace_period_minutes: 20
  idle_reminder_interval_hours: 2
  idle_escalation_hours: 3

include_assignment_pending_in_total: false
identity_map_path: "identity_map.json"
db_path: "pr_helper.db"
```

### `identity_map.json`

Maps GitHub logins to Slack email addresses. At startup the bot resolves each email to a Slack user ID via `users.lookupByEmail`. If a user isn't in the map, or if their email can't be resolved, the bot falls back to mentioning them by GitHub username as plain text.

```json
{
  "sam": "sam@example.com",
  "alice": "alice@example.com",
  "bob": "bob@example.com"
}
```

When someone joins the team, add one line: their GitHub username and the email address on their Slack profile.

---

## Running

### Development (Socket Mode)

```bash
uv run pr-helper --config config.yaml --debug
```

`--debug` bypasses work-hours restrictions and enables verbose logging.

To expose the GitHub webhook endpoint locally, use [smee.io](https://smee.io) or [ngrok](https://ngrok.com):

```bash
# smee.io
npx smee-client --url https://smee.io/YOUR_CHANNEL --target http://localhost:8000/webhook

# ngrok
ngrok http 8000
```

Point your GitHub webhook's Payload URL at the forwarding address.

### Production (HTTP Mode)

Set `socket_mode: false` in `config.yaml`, then run behind gunicorn:

```bash
uv run gunicorn "pr_helper.app:build_app_for_gunicorn()" \
  --workers 1 --threads 4 --bind 0.0.0.0:8000
```

> **Important:** Use `--workers 1`. APScheduler runs in-process and must not be duplicated across workers.

### Docker

```bash
docker build -t pr-helper .
docker run -d \
  --env-file .env \
  -v $(pwd)/config.yaml:/config/config.yaml \
  -v $(pwd)/identity_map.json:/app/identity_map.json \
  -v pr_helper_data:/data \
  -p 8000:8000 \
  pr-helper
```

---

## Muting reminders

Mutes are issued publicly — not via DM. If you try to mute via DM the bot will redirect you.

| Where you send the mute | Effect |
|---|---|
| Reply in a PR thread | Pauses reminders for that specific PR |
| Message in `#pr-reviews` (no thread) | Pauses all your PR reminders across every open PR you're responsible for |

```
mute 4 hours
mute 1 day
```

The bot acknowledges in the same thread or channel. The mute expiry is rounded forward to the next work-hours start, so "mute 4 hours" at 4pm on a Friday means Monday morning.

Mutes reset automatically when the PR's responsible party changes (e.g. after a re-review request).

---

## Running tests

```bash
uv run pytest
```
