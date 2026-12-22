import argparse
import logging

import uvicorn

from . import canlink
from .app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="vehicle", description="A scan tool for cars, for a device's own screen")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8950)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    # Before any thread is made: from here on only the small helper can change a network interface.
    link = canlink.start()
    uvicorn.run(create_app(link=link), host=args.host, port=args.port, log_level="warning", timeout_graceful_shutdown=2)


if __name__ == "__main__":
    main()
