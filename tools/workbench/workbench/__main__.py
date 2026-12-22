import argparse
import logging
from pathlib import Path

import uvicorn

from .app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="workbench", description="Controls for the bench, from Home Assistant")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8760)
    sub = parser.add_subparsers(dest="command")
    card = sub.add_parser("ha-card", help="write the Home Assistant card and its configuration")
    card.add_argument("out", type=Path, help="the folder to write workbench-card.js (and .yaml) into")
    card.add_argument("--layout", type=Path, help="a workbench.toml to write the card's configuration from")
    card.add_argument("--web", action="store_true", help="the web look instead of the touch-panel look")
    card.add_argument("--grid", action="store_true", help="every section as tiles instead of the bench screen")
    args = parser.parse_args()
    if args.command == "ha-card":
        from . import hacard
        for path in hacard.write(args.out, args.layout, kiosk=not args.web,
                                 view="grid" if args.grid else "panel"):
            print(path)
        return
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    uvicorn.run(create_app(), host=args.host, port=args.port, log_level="warning", timeout_graceful_shutdown=2)


if __name__ == "__main__":
    main()
