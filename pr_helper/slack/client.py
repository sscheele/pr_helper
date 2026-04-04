"""
Thin wrapper around the Slack WebClient for sending messages.
Centralizes channel resolution and error handling.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from typing import Any

from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from pr_helper.config.schema import AppConfig
from pr_helper.db import queries
from pr_helper.services.work_hours import maybe_send

logger = logging.getLogger(__name__)


class SlackMessenger:
    """
    Sends Slack messages, respecting work-hours gating.
    All outgoing messages go through this class.
    """

    def __init__(self, client: WebClient, config: AppConfig, db_conn_fn) -> None:
        self._client = client
        self._config = config
        self._db_conn_fn = db_conn_fn  # callable → sqlite3.Connection

    def _channel_id(self) -> str:
        """Resolve channel name to ID (pass-through if already an ID)."""
        return self._config.slack.channel

    def post_to_channel(
        self,
        text: str,
        thread_ts: str | None = None,
        channel: str | None = None,
    ) -> str | None:
        """
        Post to the configured PR channel (or specified channel).
        Returns the message timestamp (ts) for use as thread root.
        Respects work-hours gating.
        """
        ch = channel or self._channel_id()
        kwargs: dict[str, Any] = {"channel": ch, "text": text}
        if thread_ts:
            kwargs["thread_ts"] = thread_ts

        def send():
            return self._send(**kwargs)

        def queue():
            conn = self._db_conn_fn()
            queries.enqueue_message(conn, ch, {"text": text}, thread_ts=thread_ts)

        maybe_send(
            self._config.work_hours,
            self._config.debug,
            send,
            queue,
        )

        # If we sent synchronously, return the ts; if queued, return None
        if self._config.debug or self._is_work_hours_now():
            return self._last_ts
        return None

    def send_dm(self, slack_user_id: str, text: str) -> None:
        """Send a DM to a Slack user. Respects work-hours gating."""
        def send():
            self._send(channel=slack_user_id, text=text)

        def queue():
            conn = self._db_conn_fn()
            queries.enqueue_message(conn, slack_user_id, {"text": text})

        maybe_send(self._config.work_hours, self._config.debug, send, queue)

    def _send(self, **kwargs: Any) -> dict:
        try:
            resp = self._client.chat_postMessage(**kwargs)
            self._last_ts = resp["ts"]
            return resp
        except SlackApiError as e:
            logger.error("Slack API error: %s", e.response["error"])
            raise

    def _is_work_hours_now(self) -> bool:
        from datetime import datetime, timezone
        from pr_helper.services.work_hours import is_work_hours
        return is_work_hours(datetime.now(timezone.utc), self._config.work_hours)

    def drain_queue(self) -> None:
        """Send all queued messages. Called at start of work hours."""
        conn = self._db_conn_fn()
        pending = queries.get_pending_messages(conn)
        logger.info("Draining %d queued messages", len(pending))
        for msg in pending:
            try:
                payload = json.loads(msg["payload"])
                kwargs: dict[str, Any] = {"channel": msg["channel"], **payload}
                if msg["thread_ts"]:
                    kwargs["thread_ts"] = msg["thread_ts"]
                self._client.chat_postMessage(**kwargs)
                queries.mark_message_delivered(conn, msg["id"])
            except Exception:
                logger.exception("Failed to deliver queued message id=%s", msg["id"])
