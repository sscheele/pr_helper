"""
Flask application factory. Mounts the GitHub webhook Blueprint
and (in HTTP mode) the Slack Bolt handler.
"""
from __future__ import annotations

from flask import Flask

from pr_helper.config.schema import AppConfig
from pr_helper.github.webhook import blueprint as github_blueprint


def create_flask_app(config: AppConfig, bolt_app=None) -> Flask:
    """
    Create the Flask app.
    - Always mounts the GitHub webhook Blueprint at /webhook.
    - In HTTP mode (socket_mode=False), also mounts Slack Bolt at /slack/events.
    """
    app = Flask(__name__)
    app.config["GITHUB_WEBHOOK_SECRET"] = config.github.webhook_secret

    app.register_blueprint(github_blueprint)

    if not config.slack.socket_mode and bolt_app is not None:
        from slack_bolt.adapter.flask import SlackRequestHandler
        from flask import request

        handler = SlackRequestHandler(bolt_app)

        @app.route("/slack/events", methods=["POST"])
        def slack_events():
            return handler.handle(request)

    return app
