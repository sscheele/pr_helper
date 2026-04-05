"""
Application factory: wires all components together.
"""
from __future__ import annotations

import logging

from pr_helper.config import AppConfig
from pr_helper.config.loader import load_identity_map
from pr_helper.db import get_db, init_db, run_migrations
from pr_helper.github.client import GitHubClient
from pr_helper.scheduler.jobs import (
    init_jobs,
    rehydrate_jobs,
    schedule_recurring_jobs,
)
from pr_helper.scheduler.setup import create_scheduler
from pr_helper.slack.client import SlackMessenger

logger = logging.getLogger(__name__)


def build_app(config: AppConfig):
    """
    Initialize all components and return a (flask_app, scheduler) tuple.
    Call this once at startup.
    """
    # 1. Database
    init_db(config.db_path)
    conn = get_db()
    run_migrations(conn)

    # 2. Slack client (needed before identity resolution)
    from slack_sdk import WebClient
    slack_web_client = WebClient(token=config.slack.bot_token)

    # 3. Identity map: resolve github_login → email → slack_user_id
    email_map = load_identity_map(config.identity_map_path)  # {github_login: email}
    identity_map = _resolve_emails_to_slack_ids(email_map, slack_web_client)
    from pr_helper.db.queries import bulk_upsert_identity_map
    bulk_upsert_identity_map(conn, identity_map)
    logger.info(
        "Resolved %d/%d identity mappings from email",
        len(identity_map), len(email_map),
    )

    messenger = SlackMessenger(
        client=slack_web_client,
        config=config,
        db_conn_fn=get_db,
    )

    # 4. GitHub client
    github_client = GitHubClient(token=config.github.token)

    # 5. Scheduler
    scheduler = create_scheduler()

    # 6. Initialize scheduler jobs module
    init_jobs(config, get_db, messenger, scheduler, identity_map)

    # 7. Initialize handlers module
    from pr_helper.handlers import init_handlers
    init_handlers(
        messenger=messenger,
        config=config,
        db_conn_fn=get_db,
        scheduler=scheduler,
        github_client=github_client,
        identity_map=identity_map,
    )

    # 8. Create Slack Bolt app
    from pr_helper.slack.bot import create_bolt_app
    bolt_app = create_bolt_app(config, get_db, messenger, scheduler)

    # 9. Create Flask app
    from pr_helper.server import create_flask_app
    flask_app = create_flask_app(config, bolt_app)

    # 10. Start scheduler and register recurring jobs
    scheduler.start()
    schedule_recurring_jobs(config, scheduler)

    # 11. Rehydrate jobs for open PRs
    rehydrate_jobs(config, get_db, scheduler)

    # 12. Start Socket Mode handler if configured
    socket_handler = None
    if config.slack.socket_mode:
        if not config.slack.app_token:
            raise ValueError("slack.app_token is required for Socket Mode")
        from slack_bolt.adapter.socket_mode import SocketModeHandler
        socket_handler = SocketModeHandler(bolt_app, config.slack.app_token)
        socket_handler.connect()
        logger.info("Slack Socket Mode connected")

    logger.info("PR Helper initialized successfully")
    return flask_app, scheduler, socket_handler


def _resolve_emails_to_slack_ids(
    email_map: dict[str, str],
    client,
) -> dict[str, str]:
    """
    Given {github_login: email}, return {github_login: slack_user_id}.
    Entries whose email cannot be resolved are omitted with a warning.
    """
    from slack_sdk.errors import SlackApiError

    resolved: dict[str, str] = {}
    for github_login, email in email_map.items():
        try:
            resp = client.users_lookupByEmail(email=email)
            resolved[github_login] = resp["user"]["id"]
        except SlackApiError as e:
            logger.warning(
                "Could not resolve email %r for GitHub user %r: %s",
                email, github_login, e.response.get("error", str(e)),
            )
        except Exception as e:
            logger.warning(
                "Unexpected error resolving email %r for %r: %s",
                email, github_login, e,
            )
    return resolved
