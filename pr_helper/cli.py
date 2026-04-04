"""
CLI entry point for PR Helper.
"""
from __future__ import annotations

import argparse
import logging
import sys


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="pr-helper",
        description="Slack bot for structured PR review tracking.",
    )
    parser.add_argument(
        "--config",
        default="config.yaml",
        metavar="PATH",
        help="Path to YAML config file (default: config.yaml)",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug mode: bypass work-hours restrictions, verbose logging",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="HTTP port to listen on (default: 8000)",
    )
    parser.add_argument(
        "--host",
        default="0.0.0.0",
        help="Host to bind to (default: 0.0.0.0)",
    )
    return parser.parse_args(argv)


def setup_logging(debug: bool) -> None:
    level = logging.DEBUG if debug else logging.INFO
    logging.basicConfig(
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
        level=level,
    )
    # Quiet down noisy libraries
    logging.getLogger("slack_bolt").setLevel(logging.WARNING if not debug else logging.DEBUG)
    logging.getLogger("slack_sdk").setLevel(logging.WARNING if not debug else logging.DEBUG)
    logging.getLogger("apscheduler").setLevel(logging.WARNING if not debug else logging.DEBUG)
    logging.getLogger("werkzeug").setLevel(logging.WARNING if not debug else logging.DEBUG)
