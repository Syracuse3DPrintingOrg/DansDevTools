import argparse
import logging

import uvicorn

from . import canlink
from .app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="bus-monitor", description="Live view of bench buses, with faults picked out")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8730)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    # Before any thread is made: from here on only the small helper can change a network interface.
    link = canlink.start()
    # pymodbus logs every timeout and reconnect itself; the page already shows them once each.
    logging.getLogger("pymodbus").setLevel(logging.CRITICAL)
    uvicorn.run(create_app(link=link), host=args.host, port=args.port, log_level="warning", timeout_graceful_shutdown=3)


if __name__ == "__main__":
    main()
