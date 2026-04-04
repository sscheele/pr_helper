"""
Entry point: python -m pr_helper
"""
from __future__ import annotations

import sys

from pr_helper.cli import parse_args, setup_logging


def main(argv=None) -> None:
    args = parse_args(argv)
    setup_logging(args.debug)

    import logging
    logger = logging.getLogger(__name__)

    from dotenv import load_dotenv
    load_dotenv()  # loads .env into os.environ before config parsing

    from pr_helper.config import load_config
    try:
        config = load_config(args.config, debug=args.debug)
    except (FileNotFoundError, ValueError) as e:
        print(f"Config error: {e}", file=sys.stderr)
        sys.exit(1)

    from pr_helper.app import build_app
    flask_app, scheduler, socket_handler = build_app(config)

    logger.info("Starting PR Helper on %s:%d", args.host, args.port)
    try:
        flask_app.run(host=args.host, port=args.port, use_reloader=False)
    except KeyboardInterrupt:
        logger.info("Shutting down...")
    finally:
        scheduler.shutdown(wait=False)
        if socket_handler:
            socket_handler.close()


if __name__ == "__main__":
    main()
