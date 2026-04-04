"""
Flask Blueprint for receiving and validating GitHub webhooks.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging

from flask import Blueprint, current_app, request

logger = logging.getLogger(__name__)

blueprint = Blueprint("github_webhook", __name__)


def _verify_signature(payload_bytes: bytes, secret: str, signature_header: str | None) -> bool:
    if not signature_header:
        return False
    if not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(
        secret.encode("utf-8"),
        payload_bytes,
        hashlib.sha256,
    ).hexdigest()
    received = signature_header[len("sha256="):]
    return hmac.compare_digest(expected, received)


@blueprint.route("/webhook", methods=["POST"])
def github_webhook():
    from pr_helper.handlers import dispatch_github_event  # avoid circular import

    secret = current_app.config["GITHUB_WEBHOOK_SECRET"]
    raw_body = request.get_data()
    sig = request.headers.get("X-Hub-Signature-256")

    if not _verify_signature(raw_body, secret, sig):
        logger.warning("GitHub webhook signature validation failed")
        return {"error": "invalid signature"}, 403

    event_type = request.headers.get("X-GitHub-Event", "")
    delivery_id = request.headers.get("X-GitHub-Delivery", "")

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError:
        return {"error": "invalid JSON"}, 400

    logger.debug("Received GitHub event: %s (delivery: %s)", event_type, delivery_id)

    # Dispatch asynchronously to avoid blocking GitHub's delivery timeout
    # For simplicity, we process synchronously here — the handler is fast
    # (DB write + schedule job), and we return 200 immediately.
    try:
        dispatch_github_event(event_type, payload)
    except Exception:
        logger.exception("Error dispatching GitHub event %s", event_type)
        # Still return 200 to prevent GitHub retries for transient errors
        # that we'll handle via our own retry/queue mechanism

    return {"ok": True}, 200
