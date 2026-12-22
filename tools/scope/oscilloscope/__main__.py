import argparse
import logging
import sys
import tempfile
from pathlib import Path

import uvicorn

from .app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="oscilloscope", description="An oscilloscope for a device's screen")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8930)
    parser.add_argument("--demo", action="store_true", help="look for no scope: only /panel?demo=1 is of use then")
    parser.add_argument("--check", action="store_true", help="open the scope, measure what its USB carries at each rate, and stop")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    if args.check:
        from .check import check
        raise SystemExit(check())
    sys.setswitchinterval(0.002)              # the picture's thread works in stretches; a waiting page should not wait 5 ms for each
    app = create_app(Path(tempfile.mkdtemp(prefix="scope-")), demo_only=True) if args.demo else create_app()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning", timeout_graceful_shutdown=2)


if __name__ == "__main__":
    main()
