import argparse
import logging
import tempfile
from pathlib import Path

import uvicorn

from .app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="header_io", description="The 40-pin header of a Raspberry Pi")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8830)
    parser.add_argument("--demo", action="store_true", help="run on a header that is not there")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    if args.demo:
        from .demo import Demo
        app = create_app(Path(tempfile.mkdtemp(prefix="header-demo-")), Demo())
    else:
        app = create_app()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning", timeout_graceful_shutdown=2)


if __name__ == "__main__":
    main()
