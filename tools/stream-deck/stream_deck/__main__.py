import argparse
import logging
import signal

import uvicorn

from .app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="stream-deck", description="A Stream Deck as a DDT device's key panel")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8770)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    # SIGTERM goes through uvicorn's shutdown, which stops the deck thread between images.
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    uvicorn.run(create_app(), host=args.host, port=args.port, log_level="warning", timeout_graceful_shutdown=3)


if __name__ == "__main__":
    main()
