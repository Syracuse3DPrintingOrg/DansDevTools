import argparse
import logging
import tempfile
from pathlib import Path

import uvicorn

from .app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="thermal_camera", description="A thermal camera for a device's screen")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8940)
    parser.add_argument("--demo", action="store_true", help="look for no sensor: only /panel?demo=1 is of use then")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    app = create_app(Path(tempfile.mkdtemp(prefix="thermal-")), demo_only=True) if args.demo else create_app()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning", timeout_graceful_shutdown=2)


if __name__ == "__main__":
    main()
