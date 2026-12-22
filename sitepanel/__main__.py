import argparse
import logging

import uvicorn

from .app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="sitepanel", description="A server's web page on this device's screen")
    parser.add_argument("--tool", required=True, help="the DDT tool's name; its settings are /etc/ddt/<tool>.<name>")
    parser.add_argument("--title", required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    # Loopback only: the device's own screen is the one reader. Everyone else opens the server itself.
    uvicorn.run(create_app(args.tool, args.title, args.port), host="127.0.0.1", port=args.port,
                log_level="warning", access_log=False, timeout_graceful_shutdown=2)


if __name__ == "__main__":
    main()
